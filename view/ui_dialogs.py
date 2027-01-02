"""Tkinter 对话框：时间调试、设置、局域网连接、密钥验证。"""
import threading
import time
import tkinter as tk
from datetime import datetime, timedelta
from tkinter import messagebox, simpledialog, ttk

from core import auth
from core import autostart
from store import schedule_core as sch
from core.touch_keyboard import bind_touch_keyboard
from view.ui_round import ChoiceChip
from view.ui_theme import (
    BG_CELL, BG_CELL_ALT, BG_COUNTING, BG_DANGER, BG_IN_CLASS, BG_MAIN,
    BG_PANEL, BG_PREBELL, BG_ACTIVE, BTN_PRIMARY_HOVER, BTN_DANGER_HOVER,
    FG_ACCENT, FG_DANGER, FG_DIM, FG_OK, FG_ON_PRIMARY, FG_TEXT, FG_WARN,
    center_window, dpi_scale, fit_tree_columns,
)


class TimeDebugDialog:
    """
    时间调试工具 —— 临时修改系统时间，用于观察 backend_service.py
    是否按预期拉起 overlay_window.py。修改后不退出进程，
    关闭主窗口时自动恢复北京时间，避免系统时钟被永久改坏。
    """

    def __init__(self, parent):
        from datetime import datetime as dt_cls
        from core import time_debug

        self.win = tk.Toplevel(parent)
        self.root = parent
        self.win.title("时间调试工具")
        self.win.configure(bg=BG_MAIN)
        self.win.transient(parent)
        self.win.grab_set()

        tk.Label(self.win, text="🕒 临时修改系统时间", font=("Microsoft YaHei UI", 14, "bold"),
                 bg=BG_MAIN, fg=FG_WARN).pack(pady=(16, 4))
        tk.Label(self.win,
                 text="设完后本进程会立刻退出，\n观察 backend_service.py 拉 overlay_window.py 全屏倒计时",
                 font=("Microsoft YaHei UI", 9), bg=BG_MAIN, fg=FG_DIM, justify=tk.CENTER)\
            .pack(pady=(0, 10))

        info = tk.Frame(self.win, bg=BG_PANEL)
        info.pack(fill=tk.X, padx=18, pady=4)
        tk.Label(info, text="当前系统时间", font=("Microsoft YaHei UI", 9),
                 bg=BG_PANEL, fg=FG_DIM).pack(pady=(10, 2))
        self.now_label = tk.Label(info, text="", font=("Consolas", 18, "bold"),
                                  bg=BG_PANEL, fg=FG_ACCENT)
        self.now_label.pack(pady=(0, 10))

        form = tk.Frame(self.win, bg=BG_MAIN)
        form.pack(fill=tk.X, padx=18, pady=6)
        tk.Label(form, text="目标时间（HH:MM:SS  或  YYYY-MM-DD HH:MM:SS）",
                 font=("Microsoft YaHei UI", 9), bg=BG_MAIN, fg=FG_DIM)\
            .pack(anchor=tk.W, pady=(0, 4))
        self.entry = tk.Entry(form, font=("Consolas", 12), bg=BG_PANEL, fg=FG_TEXT,
                              insertbackground=FG_TEXT, relief=tk.FLAT)
        self.entry.pack(fill=tk.X, ipady=4, pady=(0, 4))
        self.entry.insert(0, dt_cls.now().strftime("%H:%M:%S"))

        quick = tk.Frame(self.win, bg=BG_MAIN)
        quick.pack(fill=tk.X, padx=18, pady=(8, 4))

        def fill_quick(offset: int, label: str):
            info = sch.find_current_period()
            target = None
            if info.get("next_start"):
                target = info["next_start"] - timedelta(minutes=offset)
            else:
                today = dt_cls.now().date()
                # 正课 + 午间小练 + 晚辅，全都能快速跳转到倒计时窗口
                for slot in sch.day_slots(dt_cls.now().weekday()):
                    t = dt_cls.combine(today, slot["start"]) - timedelta(minutes=offset)
                    if t > dt_cls.now():
                        target = t
                        break
            if target is None:
                return
            self.entry.delete(0, tk.END)
            self.entry.insert(0, target.strftime("%H:%M:%S"))
            self._status(f"已填入：{target.strftime('%H:%M:%S')}  —— {label}", FG_ACCENT)

        # 按下一节课所属时间块的预备铃设置计算快捷偏移
        probe = sch.find_current_period()
        prebell_on = probe.get("prebell_enabled", True)
        prebell_minutes = probe.get("prebell_ahead_minutes", 0) if prebell_on else 0
        countdown_minutes = prebell_minutes + probe.get("countdown_lead_minutes", 0)
        tk.Button(quick, text=f"课前 {countdown_minutes} 分（倒计开始）", width=18,
                  command=lambda: fill_quick(countdown_minutes, "backend 应立刻弹 overlay"),
                  bg=BG_CELL, fg=FG_TEXT, activebackground=BG_CELL_ALT,
                  relief=tk.FLAT, font=("Microsoft YaHei UI", 9), pady=4, cursor="hand2")\
            .pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(quick, text=f"课前 {prebell_minutes} 分（预备铃）", width=16,
                  command=lambda: fill_quick(prebell_minutes, "预备铃，倒计时结束"),
                  bg=BG_CELL, fg=FG_TEXT, activebackground=BG_CELL_ALT,
                  relief=tk.FLAT, font=("Microsoft YaHei UI", 9), pady=4, cursor="hand2")\
            .pack(side=tk.LEFT)

        # 卫生日报全屏效果预览（与每天首次开机时的展示完全一致）
        preview = tk.Frame(self.win, bg=BG_MAIN)
        preview.pack(fill=tk.X, padx=18, pady=(8, 0))
        tk.Button(preview, text="🖥 预览昨日卫生扣分（全屏）",
                  command=self._preview_hygiene,
                  bg=BG_CELL, fg=FG_TEXT, activebackground=BG_CELL_ALT,
                  relief=tk.FLAT, font=("Microsoft YaHei UI", 9), pady=4,
                  cursor="hand2").pack(fill=tk.X)

        self.status_label = tk.Label(self.win, text="", font=("Microsoft YaHei UI", 9),
                                      bg=BG_MAIN, fg=FG_DANGER,
                                      wraplength=int(420 * dpi_scale(self.win)), justify=tk.LEFT)
        self.status_label.pack(fill=tk.X, padx=18, pady=6)

        row = tk.Frame(self.win, bg=BG_MAIN)
        row.pack(fill=tk.X, padx=18, pady=(4, 4))

        def run_async(fn, ok_text, fail_prefix):
            """set/restore 可能弹 UAC，放到后台线程，避免卡死 Tk 主线程。"""
            for b in (btn_set, btn_restore):
                b.config(state=tk.DISABLED)
            self._status("正在处理…若弹出 UAC，请点击「是」", FG_WARN)

            def worker():
                try:
                    ok, msg = fn()
                except Exception as exc:          # pragma: no cover
                    ok, msg = False, str(exc)

                def done():
                    if not self.win.winfo_exists():
                        return
                    for b in (btn_set, btn_restore):
                        b.config(state=tk.NORMAL)
                    if ok:
                        self._status(ok_text(msg), FG_OK)
                    else:
                        self._status(fail_prefix + msg, FG_DANGER)
                self.win.after(0, done)

            threading.Thread(target=worker, daemon=True).start()

        def apply_time():
            text = self.entry.get().strip()
            target = None
            for fmt in ("%H:%M:%S", "%H:%M", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S"):
                try:
                    target = dt_cls.strptime(text, fmt)
                    break
                except ValueError:
                    continue
            if target is None:
                self._status("时间格式不正确", FG_DANGER)
                return
            if len(text) <= 8:
                target = dt_cls.combine(dt_cls.now().date(), target.time())

            def success(msg):
                # 关闭主窗口时由 main.on_close 恢复北京时间，绝不静默遗留错误时钟
                self.root._system_time_modified = True
                return ("✓ " + msg +
                        "\n后端会按新时间拉起 overlay；关闭主窗口即自动恢复北京时间")

            run_async(lambda: time_debug.set_system_time(target),
                      success, "✗ ")

        def restore_beijing():
            def success(msg):
                self.root._system_time_modified = False
                return "✓ " + msg + "\n系统时间已恢复，现在是北京时间"

            run_async(time_debug.restore_beijing_time, success, "✗ ")

        btn_set = tk.Button(row, text="🎯 设置系统时间", command=apply_time,
                            bg=BG_DANGER, fg=FG_ON_PRIMARY, activebackground=BTN_DANGER_HOVER,
                            relief=tk.FLAT, font=("Microsoft YaHei UI", 11, "bold"),
                            padx=14, pady=8, cursor="hand2")
        btn_set.pack(fill=tk.X, pady=(0, 6))
        btn_restore = tk.Button(row, text="🔄 恢复北京时间", command=restore_beijing,
                                bg=BG_IN_CLASS, fg=FG_ON_PRIMARY, activebackground=BTN_PRIMARY_HOVER,
                                relief=tk.FLAT, font=("Microsoft YaHei UI", 10),
                                padx=14, pady=6, cursor="hand2")
        btn_restore.pack(fill=tk.X)

        tk.Label(self.win,
                 text="提示：设置时间为系统级操作，普通用户会弹 UAC 确认。\n"
                      "修改后关闭主窗口会自动恢复北京时间。",
                 font=("Microsoft YaHei UI", 8),
                 bg=BG_MAIN, fg=FG_DIM, justify=tk.LEFT)\
            .pack(anchor=tk.W, padx=18, pady=(10, 14))

        # 内容建完后再按实际尺寸居中
        center_window(self.win, parent, 460, 540)

        self._tick()

    def _preview_hygiene(self):
        """调试用：全屏展示当前卫生扣分（与开机自动展示同一套界面）。"""
        try:
            from view import hygiene
        except Exception as exc:
            self._status(f"✗ 卫生模块加载失败：{exc}", FG_DANGER)
            return
        # 调试窗口是 grab 状态，先释放，日报关闭后恢复
        self.win.grab_release()
        report = hygiene.show_daily_report(self.root)
        if report is None:
            self._status("当前没有卫生扣分记录，无可展示内容", FG_WARN)
            try:
                self.win.grab_set()
            except tk.TclError:
                pass
            return
        self._status("已全屏展示昨天的卫生扣分（Esc 关闭）", FG_ACCENT)

        def restore(event):
            if event is not None and event.widget is not report:
                return
            try:
                if self.win.winfo_exists():
                    self.win.grab_set()
            except tk.TclError:
                pass

        report.bind("<Destroy>", restore)

    def _status(self, text: str, color: str = FG_DANGER):
        self.status_label.config(text=text, fg=color)

    def _tick(self):
        try:
            self.now_label.config(text=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        except Exception:
            pass
        self.win.after(500, self._tick)


class ToggleSwitch(tk.Canvas):
    """iOS 风格开关：圆角矩形轨道 + 圆形滑块；左=关，右=开。"""

    def __init__(self, parent, variable, command=None, bg=BG_PANEL, **kw):
        self._var = variable
        self._cmd = command
        self._k = dpi_scale(parent)
        self._sw = max(34, int(round(46 * self._k)))
        self._sh = max(20, int(round(26 * self._k)))
        super().__init__(parent, width=self._sw, height=self._sh, bg=bg,
                         highlightthickness=0, bd=0, cursor="hand2", **kw)
        self.bind("<Button-1>", self._on_click)
        self.bind("<Configure>", lambda e: self._draw())
        try:
            self._trace = variable.trace_add("write", lambda *a: self._draw())
        except Exception:
            self._trace = None
        self._draw()

    def _on_click(self, _event=None):
        try:
            self._var.set(not bool(self._var.get()))
        except Exception:
            return
        if self._cmd:
            self._cmd()

    def _draw(self):
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        from view import ui_tokens as T
        w, h = self.winfo_width(), self.winfo_height()
        if w <= 4 or h <= 4:
            w, h = self._sw, self._sh
        k = self._k
        on = bool(self._var.get())
        track = BG_IN_CLASS if on else T.blend(BG_PANEL, FG_DIM, 0.36)
        pad = max(2, int(round(2.0 * k)))
        # 圆弧胶囊轨道 + 圆形滑块；用 PIL 超采样抗锯齿绘制，避免 Canvas 矢量边缘锯齿
        try:
            from PIL import Image, ImageDraw, ImageFilter, ImageTk
        except Exception:
            self._draw_vector(w, h, on, track, pad)
            return
        ss = 4
        W, H = w * ss, h * ss
        bg = self.cget("bg")
        img = Image.new("RGB", (W, H), T.hex_to_rgb(bg))
        dr = ImageDraw.Draw(img)
        r = (h - 2) / 2.0
        dr.rounded_rectangle([ss, ss, W - 1 - ss, H - 1 - ss],
                             radius=r * ss, fill=track)
        kr = max(4.0, (h - 2) / 2.0 - pad)
        cx = (w - 1 - pad - kr) if on else (1 + pad + kr)
        cy = h / 2.0
        # 滑块下方柔和投影
        off_y = max(0.8, k * 0.6)
        shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        sd = ImageDraw.Draw(shadow)
        sd.ellipse([(cx - kr) * ss, (cy - kr + off_y) * ss,
                    (cx + kr) * ss, (cy + kr + off_y) * ss],
                   fill=(0, 0, 0, 64))
        shadow = shadow.filter(ImageFilter.GaussianBlur(
            radius=max(1.0, k * ss * 0.7)))
        img = Image.alpha_composite(img.convert("RGBA"), shadow).convert("RGB")
        dr = ImageDraw.Draw(img)
        dr.ellipse([(cx - kr) * ss, (cy - kr) * ss,
                    (cx + kr) * ss, (cy + kr) * ss], fill="#FFFFFF")
        img = img.resize((w, h), Image.LANCZOS)
        photo = ImageTk.PhotoImage(img, master=self)
        self._photo = photo
        self.delete("all")
        self.create_image(0, 0, image=photo, anchor="nw")

    def _draw_vector(self, w, h, on, track, pad):
        """PIL 不可用时的回退：Canvas 矢量绘制。"""
        from view import ui_tokens as T
        self.delete("all")
        r = (h - 2) / 2
        cy = h / 2
        cx_l = 1 + r
        cx_r = w - 1 - r
        pts = []
        steps = 20
        import math
        for i in range(steps + 1):
            a = math.pi / 2 + math.pi * i / steps
            pts.extend((cx_l + r * math.cos(a), cy + r * math.sin(a)))
        for i in range(steps + 1):
            a = -math.pi / 2 + math.pi * i / steps
            pts.extend((cx_r + r * math.cos(a), cy + r * math.sin(a)))
        self.create_polygon(pts, fill=track, outline="")
        kr = max(4.0, (h - 2) / 2 - pad)
        cx = (w - 1 - pad - kr) if on else (1 + pad + kr)
        shadow = T.blend(track, "#000000", 0.16)
        self.create_oval(cx - kr, cy - kr + max(1, self._k * 0.4),
                         cx + kr, cy + kr + max(1, self._k * 0.4),
                         fill=shadow, outline="")
        self.create_oval(cx - kr, cy - kr, cx + kr, cy + kr,
                         fill="#FFFFFF", outline="")


class SettingsDialog:
    """设置对话框：开机自启 + 禁用时间段管理。"""

    class _NullUI:
        """当 ScheduleUI 不存在时的空对象 fallback。"""
        def refresh_grid(self): pass
        def refresh_personalization(self): pass
        def apply_theme(self, theme=None): pass
        def _set_status(self, msg): pass
        def _refresh_autostart_status(self): pass

    def __init__(self, root, backend, ui):
        self.root = root
        self.backend = backend
        self.ui = ui if ui is not None else self._NullUI()

        self.win = tk.Toplevel(root)
        self.win.title("设置")
        self.win.configure(bg=BG_MAIN)
        self.win.transient(root)
        self.win.grab_set()

        notebook = ttk.Notebook(self.win)
        notebook.pack(fill=tk.BOTH, expand=True, padx=12, pady=12)

        self._tab_personalization(notebook)
        self._tab_autostart(notebook)
        self._tab_disabled(notebook)
        self._tab_override(notebook)
        self._tab_password(notebook)
        self._tab_cloud(notebook)
        self._tab_binding(notebook)

        # 选项卡内容建完后再居中并按内容自适应尺寸（按 DPI 放大，且保证全部 Tab 文字完整居中）
        try:
            k_ui = dpi_scale(self.win)
            import tkinter.font as tkfont
            tab_font = tkfont.Font(root=self.win, font=("Microsoft YaHei UI", 10))
            tabs_w = 0
            for idx in range(notebook.index("end")):
                txt = str(notebook.tab(idx, "text") or "")
                tabs_w += tab_font.measure(txt) + 2 * 14 + 12
            win_w = max(int(620 * k_ui), int(tabs_w + 48))
            win_h = int(700 * k_ui)
            center_window(self.win, root, win_w, win_h, scale=False)
        except Exception:
            center_window(self.win, root, 620, 700)

    # ---- Tab: 个性化 ----
    def _tab_personalization(self, nb):
        from core import prefs
        from view import ui_tokens as T

        tab = tk.Frame(nb, bg=BG_PANEL)
        nb.add(tab, text="个性化")

        data = prefs.load()
        try:
            T.sync_dpi(self.win)
        except Exception:
            pass
        theme_pref = data["theme"]
        sched_pref = data["schedule"]
        text_pref = data["long_text"]

        follow_var = tk.BooleanVar(value=bool(theme_pref["follow_system"]))
        mode_var = tk.StringVar(value=theme_pref["mode"])
        auto_var = tk.BooleanVar(value=bool(sched_pref["auto_fit"]))
        cell_w_var = tk.StringVar(value=str(sched_pref["cell_w"]))
        cell_h_var = tk.StringVar(value=str(sched_pref["cell_h"]))
        nav_var = tk.StringVar(value=sched_pref["nav"])
        long_var = tk.StringVar(value=text_pref["mode"])

        def section(parent, text):
            return tk.Label(parent, text=text, font=("Microsoft YaHei UI", 11, "bold"),
                            bg=BG_PANEL, fg=FG_ACCENT, anchor="w")

        def option_label(parent, text):
            return tk.Label(parent, text=text, font=("Microsoft YaHei UI", 9),
                            bg=BG_PANEL, fg=FG_DIM, anchor="w")

        def field_label(parent, text):
            return tk.Label(parent, text=text, font=("Microsoft YaHei UI", 10),
                            bg=BG_PANEL, fg=FG_TEXT, anchor="w")

        disabled_fg = T.blend(BG_PANEL, FG_DIM, 0.58)

        def radio(parent, text, variable, value, **kw):
            kw.pop("command", None)
            return ChoiceChip(parent, text=text, variable=variable, value=value,
                              command=lambda: on_change(),
                              font=("Microsoft YaHei UI", 10), bg=BG_PANEL,
                              padx=12, pady=6, **kw)

        def switch_row(parent, text, variable):
            row = tk.Frame(parent, bg=BG_PANEL)
            tk.Label(row, text=text, font=("Microsoft YaHei UI", 10),
                     bg=BG_PANEL, fg=FG_TEXT, anchor="w").pack(side=tk.LEFT)
            ToggleSwitch(row, variable, command=lambda: on_change(),
                         bg=BG_PANEL).pack(side=tk.RIGHT)
            return row

        # ===== 主题 =====
        section(tab, "主题").pack(anchor=tk.W, padx=16, pady=(14, 4))
        follow_row = switch_row(tab, "跟随系统（默认开启）", follow_var)
        follow_row.pack(fill=tk.X, padx=20)
        mode_row = tk.Frame(tab, bg=BG_PANEL)
        mode_row.pack(fill=tk.X, padx=36, pady=(4, 0))
        rb_light = radio(mode_row, "浅色", mode_var, "light", command=lambda: on_change())
        rb_light.pack(side=tk.LEFT, padx=(0, 10))
        rb_dark = radio(mode_row, "深色", mode_var, "dark", command=lambda: on_change())
        rb_dark.pack(side=tk.LEFT)
        mode_hint = option_label(tab, "关闭「跟随系统」后可选择「浅色」或「深色」")
        mode_hint.pack(anchor=tk.W, padx=20, pady=(2, 0))

        # ===== 主页面课程显示 =====
        section(tab, "主页面课程显示").pack(anchor=tk.W, padx=16, pady=(12, 4))
        auto_row = switch_row(tab, "自动适应（默认开启，随窗口自适应铺满）", auto_var)
        auto_row.pack(fill=tk.X, padx=20)
        sched_hint = option_label(tab, "关闭「自动适应」后可设置单个科目大小与翻页 / 滑动")
        sched_hint.pack(anchor=tk.W, padx=20, pady=(2, 0))

        fixed_row = tk.Frame(tab, bg=BG_PANEL)
        fixed_row.pack(fill=tk.X, padx=36, pady=(6, 0))
        fixed_lbl = field_label(fixed_row, "单个科目显示大小")
        fixed_lbl.pack(side=tk.LEFT)
        spin_w = tk.Spinbox(fixed_row, from_=prefs.CELL_W_RANGE[0],
                            to=prefs.CELL_W_RANGE[1], increment=8, width=5,
                            textvariable=cell_w_var, font=("Consolas", 10),
                            bg=BG_CELL, fg=FG_TEXT, buttonbackground=BG_CELL,
                            disabledbackground=BG_PANEL, disabledforeground=disabled_fg,
                            relief=tk.FLAT,
                            insertbackground=FG_TEXT, justify=tk.CENTER,
                            command=lambda: on_change())
        spin_w.pack(side=tk.LEFT, padx=(8, 2))
        w_unit_lbl = field_label(fixed_row, "px  ×")
        w_unit_lbl.pack(side=tk.LEFT)
        spin_h = tk.Spinbox(fixed_row, from_=prefs.CELL_H_RANGE[0],
                            to=prefs.CELL_H_RANGE[1], increment=4, width=5,
                            textvariable=cell_h_var, font=("Consolas", 10),
                            bg=BG_CELL, fg=FG_TEXT, buttonbackground=BG_CELL,
                            disabledbackground=BG_PANEL, disabledforeground=disabled_fg,
                            relief=tk.FLAT,
                            insertbackground=FG_TEXT, justify=tk.CENTER,
                            command=lambda: on_change())
        spin_h.pack(side=tk.LEFT, padx=(4, 2))
        h_unit_lbl = field_label(fixed_row, "px")
        h_unit_lbl.pack(side=tk.LEFT)

        nav_row = tk.Frame(tab, bg=BG_PANEL)
        nav_row.pack(fill=tk.X, padx=36, pady=(6, 0))
        nav_lbl = field_label(nav_row, "超出显示区域时")
        nav_lbl.pack(side=tk.LEFT)
        rb_paging = radio(nav_row, "翻页", nav_var, "paging", command=lambda: on_change())
        rb_paging.pack(side=tk.LEFT, padx=(10, 8))
        rb_slide = radio(nav_row, "滑动", nav_var, "slide", command=lambda: on_change())
        rb_slide.pack(side=tk.LEFT)

        for ent in (spin_w, spin_h):
            ent.bind("<FocusOut>", lambda e: on_change())
            ent.bind("<Return>", lambda e: on_change())

        # ===== 预览 =====
        pv_head = tk.Frame(tab, bg=BG_PANEL)
        pv_head.pack(fill=tk.X, padx=16, pady=(12, 2))
        tk.Label(pv_head, text="预览", font=("Microsoft YaHei UI", 10, "bold"),
                 bg=BG_PANEL, fg=FG_TEXT).pack(side=tk.LEFT)
        tk.Label(pv_head, text="（主页面课程显示与主题的实时效果）",
                 font=("Microsoft YaHei UI", 8), bg=BG_PANEL, fg=FG_DIM).pack(
            side=tk.LEFT, padx=(6, 0))
        k_win = dpi_scale(self.win)
        pv = tk.Canvas(tab, height=T.s(232, k_win), bg=BG_MAIN,
                       highlightthickness=1, highlightbackground=BG_CELL, bd=0)
        pv.pack(fill=tk.X, padx=16, pady=(0, 4))
        self._pv_canvas = pv
        self._pv_state = {}
        self._pv_key = None
        pv.bind("<Configure>", lambda e: refresh_preview())
        pv.bind("<Button-1>", self._on_preview_click)
        pv.bind("<MouseWheel>", self._on_preview_wheel)
        pv.bind("<Shift-MouseWheel>", self._on_preview_wheel)

        # ===== 积分及卫生界面 =====
        section(tab, "积分及卫生界面长文本").pack(anchor=tk.W, padx=16, pady=(12, 4))
        text_row = tk.Frame(tab, bg=BG_PANEL)
        text_row.pack(fill=tk.X, padx=36)
        radio(text_row, "自适应 UI 宽度（默认）", long_var, "width",
              command=lambda: on_change()).pack(side=tk.LEFT, padx=(0, 10))
        radio(text_row, "文字换行 + 自适应 UI 高度", long_var, "wrap",
              command=lambda: on_change()).pack(side=tk.LEFT)

        foot = tk.Frame(tab, bg=BG_PANEL)
        foot.pack(fill=tk.X, padx=16, pady=(12, 10))
        tk.Label(foot, text="修改即时保存，所有界面立即生效。",
                 font=("Microsoft YaHei UI", 8), bg=BG_PANEL, fg=FG_DIM).pack(side=tk.LEFT)
        tk.Button(foot, text="恢复默认", command=lambda: reset_defaults(),
                  bg=BG_CELL, fg=FG_TEXT, activebackground=BG_CELL_ALT,
                  relief=tk.FLAT, font=("Microsoft YaHei UI", 9),
                  padx=10, pady=3, cursor="hand2").pack(side=tk.RIGHT)

        def current_theme():
            cur = prefs.load()["theme"]
            if cur.get("follow_system", True):
                return T.Theme(T.detect_system_theme())
            return T.Theme("dark" if cur.get("mode") == "dark" else "light")

        def preview_subject(di, pid):
            try:
                val = self.backend.get_subject(di, pid)
                if val:
                    return val
            except Exception:
                pass
            samples = ["语文", "数学", "英语", "生物", "地理", "历史", "体育", "美术", "音乐"]
            try:
                idx = (int(pid) + di * 3) % len(samples)
            except Exception:
                idx = di % len(samples)
            return samples[idx]

        def refresh_preview(*_args):
            canvas = getattr(self, "_pv_canvas", None)
            if canvas is None or not canvas.winfo_exists():
                return
            canvas.delete("all")
            theme = current_theme()
            canvas.configure(bg=theme["bg_window"])
            w, h = canvas.winfo_width(), canvas.winfo_height()
            if w < 40 or h < 40:
                return
            k = T.dpi_scale(self.win)
            sched = prefs.schedule()
            key = (sched.get("auto_fit"), sched.get("nav"),
                   sched.get("cell_w"), sched.get("cell_h"))
            if key != self._pv_key:
                self._pv_key = key
                self._pv_state = {}
            pad = T.s(10, k)
            try:
                from view.ui_v2 import draw_schedule_grid
                draw_schedule_grid(canvas, theme, k, pad, pad, w - pad, h - pad,
                                   preview_subject, None,
                                   sched_prefs=sched, view_state=self._pv_state)
            except Exception as exc:
                canvas.create_text(w / 2, h / 2, text=f"预览绘制失败：{exc}",
                                   font=("Microsoft YaHei UI", 9),
                                   fill=theme["text_muted"], anchor="center")

        def sync_states():
            follow_on = bool(follow_var.get())
            for rb in (rb_light, rb_dark):
                rb.set_enabled(not follow_on)
            mode_hint.config(fg=disabled_fg if follow_on else FG_DIM)
            auto_on = bool(auto_var.get())
            st_sched = tk.DISABLED if auto_on else tk.NORMAL
            for widget in (spin_w, spin_h):
                widget.config(state=st_sched)
            for chip_w in (rb_paging, rb_slide):
                chip_w.set_enabled(not auto_on)
            fg_sched = disabled_fg if auto_on else FG_TEXT
            for lbl in (fixed_lbl, nav_lbl, w_unit_lbl, h_unit_lbl):
                lbl.config(fg=fg_sched)
            sched_hint.config(fg=disabled_fg if auto_on else FG_DIM)

        def read_cell(var, default):
            try:
                return int(round(float(str(var.get()).strip())))
            except (TypeError, ValueError):
                return default

        def collect():
            return {
                "theme": {"follow_system": bool(follow_var.get()),
                          "mode": mode_var.get()},
                "schedule": {
                    "auto_fit": bool(auto_var.get()),
                    "cell_w": read_cell(cell_w_var, prefs.DEFAULT["schedule"]["cell_w"]),
                    "cell_h": read_cell(cell_h_var, prefs.DEFAULT["schedule"]["cell_h"]),
                    "nav": nav_var.get(),
                },
                "long_text": {"mode": long_var.get()},
            }

        def apply_to_ui():
            ui = self.ui
            try:
                # 先做全应用主题切换（含所有已打开窗口与后续新窗口的配色常量）
                from view import ui_theme as UT
                UT.apply_theme(T.get_theme())
            except Exception as exc:
                print(f"[设置] 全局主题应用失败：{exc}")
            try:
                if hasattr(ui, "refresh_personalization"):
                    ui.refresh_personalization()
                elif hasattr(ui, "apply_theme"):
                    ui.apply_theme(T.get_theme())
                elif hasattr(ui, "refresh_grid"):
                    ui.refresh_grid()
            except Exception as exc:
                print(f"[设置] 个性化应用失败：{exc}")

        def on_change(*_args):
            saved = prefs.update(collect())
            # 输入被规范化（钳制）后回写显示值
            sched = saved["schedule"]
            cell_w_var.set(str(sched["cell_w"]))
            cell_h_var.set(str(sched["cell_h"]))
            sync_states()
            apply_to_ui()
            refresh_preview()

        def reset_defaults():
            saved = prefs.save(prefs.DEFAULT)
            follow_var.set(saved["theme"]["follow_system"])
            mode_var.set(saved["theme"]["mode"])
            auto_var.set(saved["schedule"]["auto_fit"])
            cell_w_var.set(str(saved["schedule"]["cell_w"]))
            cell_h_var.set(str(saved["schedule"]["cell_h"]))
            nav_var.set(saved["schedule"]["nav"])
            long_var.set(saved["long_text"]["mode"])
            sync_states()
            apply_to_ui()
            refresh_preview()

        self._personalize_preview = refresh_preview
        sync_states()
        self.win.after(30, refresh_preview)

    def _on_preview_click(self, event):
        canvas = getattr(self, "_pv_canvas", None)
        if canvas is None or not canvas.winfo_exists():
            return
        controls = getattr(canvas, "_schedule_controls", {}) or {}
        x, y = event.x, event.y
        for key in ("prev_page", "next_page"):
            rect = controls.get(key)
            if rect and rect[0] <= x <= rect[2] and rect[1] <= y <= rect[3]:
                total = int(controls.get("page_total", 1) or 1)
                page = int(self._pv_state.get("page", 0) or 0)
                page += -1 if key == "prev_page" else 1
                self._pv_state["page"] = max(0, min(total - 1, page))
                getattr(self, "_personalize_preview", lambda: None)()
                return

    def _on_preview_wheel(self, event):
        canvas = getattr(self, "_pv_canvas", None)
        if canvas is None or not canvas.winfo_exists():
            return
        scroll = getattr(canvas, "_schedule_scroll", None) or {}
        if not scroll:
            return
        delta = getattr(event, "delta", 0)
        if not delta:
            return
        horizontal = bool(getattr(event, "state", 0) & 0x0001)
        axis = "h" if horizontal else "v"
        meta = scroll.get(axis)
        if not meta:
            axis = "v" if axis == "h" else "h"
            meta = scroll.get(axis)
        if not meta:
            return
        key = "x_off" if axis == "h" else "y_off"
        cur = float(self._pv_state.get(key, 0) or 0)
        from view import ui_tokens as T
        self._pv_state[key] = cur - delta / 120.0 * T.s(48, T.dpi_scale(self.win))
        getattr(self, "_personalize_preview", lambda: None)()
        return "break"

    # ---- Tab: 开机自启 ----
    def _tab_autostart(self, nb):
        tab = tk.Frame(nb, bg=BG_PANEL)
        nb.add(tab, text="开机自启")

        tk.Label(tab, text="开机自启动", font=("Microsoft YaHei UI", 14, "bold"),
                 bg=BG_PANEL, fg=FG_ACCENT).pack(pady=(16, 8))

        self.autostart_status = tk.Label(tab, text="", font=("Microsoft YaHei UI", 11),
                                         bg=BG_PANEL, fg=FG_DIM)
        self.autostart_status.pack(pady=6)

        self.autostart_cmd_label = tk.Label(tab, text="", font=("Consolas", 9),
                                            bg=BG_PANEL, fg=FG_DIM,
                                            wraplength=int(500 * dpi_scale(self.win)),
                                            justify=tk.LEFT)
        self.autostart_cmd_label.pack(pady=6)

        btn_frame = tk.Frame(tab, bg=BG_PANEL)
        btn_frame.pack(pady=14)
        tk.Button(btn_frame, text="✓ 注册开机自启", command=self._do_register,
                  bg=BG_IN_CLASS, fg=FG_ON_PRIMARY, activebackground=BTN_PRIMARY_HOVER,
                  relief=tk.FLAT, font=("Microsoft YaHei UI", 11, "bold"),
                  padx=14, pady=6, cursor="hand2").pack(side=tk.LEFT, padx=(0, 10))
        tk.Button(btn_frame, text="✗ 卸载开机自启", command=self._do_unregister,
                  bg=BG_DANGER, fg=FG_ON_PRIMARY, activebackground=BTN_DANGER_HOVER,
                  relief=tk.FLAT, font=("Microsoft YaHei UI", 11, "bold"),
                  padx=14, pady=6, cursor="hand2").pack(side=tk.LEFT)

        tk.Label(tab,
                 text="说明：使用注册表 HKCU\\...\\Run 实现，无需管理员权限。\n"
                      "打包为 exe 后将自动改为 exe 启动。",
                 font=("Microsoft YaHei UI", 9),
                 bg=BG_PANEL, fg=FG_DIM, justify=tk.LEFT).pack(pady=10)

        self._refresh_autostart_tab()

    def _refresh_autostart_tab(self):
        reg = autostart.is_registered()
        cmd = autostart.get_command()
        self.autostart_status.config(
            text="✓ 已注册" if reg else "未注册",
            fg=FG_OK if reg else FG_WARN
        )
        self.autostart_cmd_label.config(text=f"命令：{cmd}")

    def _do_register(self):
        ok, msg = autostart.register()
        messagebox.showinfo("注册结果", msg, parent=self.win)
        self._refresh_autostart_tab()
        self.ui._refresh_autostart_status()

    def _do_unregister(self):
        ok, msg = autostart.unregister()
        messagebox.showinfo("卸载结果", msg, parent=self.win)
        self._refresh_autostart_tab()
        self.ui._refresh_autostart_status()

    # ---- Tab: 禁用时间段 ----
    def _tab_disabled(self, nb):
        tab = tk.Frame(nb, bg=BG_PANEL)
        nb.add(tab, text="禁用时间段")

        tk.Label(tab, text="禁用时间段（整个程序暂停提醒）",
                 font=("Microsoft YaHei UI", 12, "bold"),
                 bg=BG_PANEL, fg=FG_WARN).pack(anchor=tk.W, padx=14, pady=(14, 6))
        tk.Label(tab, text="例：期中考试 2026-11-15 08:00 ~ 2026-11-17 17:00",
                 font=("Microsoft YaHei UI", 9),
                 bg=BG_PANEL, fg=FG_DIM).pack(anchor=tk.W, padx=14, pady=(0, 8))

        list_frame = tk.Frame(tab, bg=BG_CELL)
        list_frame.pack(fill=tk.BOTH, expand=True, padx=14, pady=4)

        tree = ttk.Treeview(list_frame, columns=("start", "end", "note"), show="headings", height=8)
        tree.heading("start", text="开始")
        tree.heading("end", text="结束")
        tree.heading("note", text="备注")
        k = dpi_scale(self.win)
        for col in ("start", "end", "note"):
            tree.column(col, width=int(140 * k))
        # 列宽随窗口宽度按比例分配，备注再长也不会被固定宽度截断
        fit_tree_columns(tree, (("start", 140), ("end", 140), ("note", 220)))
        tree.pack(fill=tk.BOTH, expand=True, side=tk.LEFT, padx=4, pady=4)
        sb = ttk.Scrollbar(list_frame, orient="vertical", command=tree.yview)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        tree.configure(yscrollcommand=sb.set)

        def refresh():
            for iid in tree.get_children():
                tree.delete(iid)
            for r in self.backend.get_all_disabled_ranges():
                tree.insert("", tk.END, values=(
                    r["start"].strftime("%Y-%m-%d %H:%M"),
                    r["end"].strftime("%Y-%m-%d %H:%M"),
                    r.get("note", ""),
                ))

        refresh()

        # 新增
        add_frame = tk.Frame(tab, bg=BG_PANEL)
        add_frame.pack(fill=tk.X, padx=14, pady=8)

        tk.Label(add_frame, text="开始", bg=BG_PANEL, fg=FG_DIM).grid(row=0, column=0, sticky="w")
        tk.Label(add_frame, text="结束", bg=BG_PANEL, fg=FG_DIM).grid(row=0, column=2, sticky="w", padx=(10, 0))

        e_start = tk.Entry(add_frame, width=18, bg=BG_CELL, fg=FG_TEXT,
                           insertbackground=FG_TEXT, relief=tk.FLAT)
        e_end = tk.Entry(add_frame, width=18, bg=BG_CELL, fg=FG_TEXT,
                         insertbackground=FG_TEXT, relief=tk.FLAT)
        e_note = tk.Entry(add_frame, width=20, bg=BG_CELL, fg=FG_TEXT,
                          insertbackground=FG_TEXT, relief=tk.FLAT)
        e_start.grid(row=1, column=0, padx=(0, 4), pady=4)
        e_end.grid(row=1, column=2, padx=(10, 4), pady=4)
        e_note.grid(row=1, column=4, padx=(10, 0), pady=4)

        # 默认值：今天开始，明天结束
        now = datetime.now()
        e_start.insert(0, now.strftime("%Y-%m-%d %H:%M"))
        e_end.insert(0, (now.replace(hour=17, minute=0) + timedelta(days=1)).strftime("%Y-%m-%d %H:%M"))

        tk.Label(add_frame, text="格式 YYYY-MM-DD HH:MM", bg=BG_PANEL, fg=FG_DIM,
                 font=("Microsoft YaHei UI", 8)).grid(row=2, column=0, columnspan=3, sticky="w")
        tk.Label(add_frame, text="备注", bg=BG_PANEL, fg=FG_DIM,
                 font=("Microsoft YaHei UI", 9)).grid(row=0, column=4, sticky="w")

        def do_add():
            try:
                s = datetime.strptime(e_start.get().strip(), "%Y-%m-%d %H:%M")
                e = datetime.strptime(e_end.get().strip(), "%Y-%m-%d %H:%M")
            except ValueError:
                messagebox.showerror("格式错误", "日期格式应为 YYYY-MM-DD HH:MM", parent=self.win)
                return
            note = e_note.get().strip()
            ok = self.backend.add_disabled_range(s, e, note)
            if ok:
                e_start.delete(0, tk.END); e_end.delete(0, tk.END); e_note.delete(0, tk.END)
                self.ui.refresh_grid()
                refresh()
                self.ui._set_status("已添加禁用时间段")
            else:
                messagebox.showerror("失败", "结束时间必须晚于开始时间", parent=self.win)

        def do_remove():
            sel = tree.selection()
            if not sel:
                return
            idx = tree.index(sel[0])
            if self.backend.remove_disabled_range(idx):
                refresh()
                self.ui.refresh_grid()
                self.ui._set_status("已删除禁用时间段")

        btn_row = tk.Frame(tab, bg=BG_PANEL)
        btn_row.pack(fill=tk.X, padx=14, pady=(4, 12))
        tk.Button(btn_row, text="➕ 添加", command=do_add,
                  bg=BG_IN_CLASS, fg=FG_ON_PRIMARY, activebackground=BTN_PRIMARY_HOVER,
                  relief=tk.FLAT, font=("Microsoft YaHei UI", 10),
                  padx=12, pady=4, cursor="hand2").pack(side=tk.LEFT, padx=(0, 8))
        tk.Button(btn_row, text="🗑 删除所选", command=do_remove,
                  bg=BG_DANGER, fg=FG_ON_PRIMARY, activebackground=BTN_DANGER_HOVER,
                  relief=tk.FLAT, font=("Microsoft YaHei UI", 10),
                  padx=12, pady=4, cursor="hand2").pack(side=tk.LEFT)

    # ---- Tab: 清除临时调课 ----
    def _tab_override(self, nb):
        tab = tk.Frame(nb, bg=BG_PANEL)
        nb.add(tab, text="临时调课")

        tk.Label(tab, text="当前临时调课记录",
                 font=("Microsoft YaHei UI", 12, "bold"),
                 bg=BG_PANEL, fg=FG_ACCENT).pack(anchor=tk.W, padx=14, pady=(14, 6))

        tree = ttk.Treeview(tab, columns=("key", "subject"), show="headings", height=10)
        tree.heading("key", text="节次")
        tree.heading("subject", text="临时科目")
        k = dpi_scale(self.win)
        for col in ("key", "subject"):
            tree.column(col, width=int(150 * k))
        # 科目名可能很长（如「语文/心理」），列宽按窗口宽度等比分配
        fit_tree_columns(tree, (("key", 110), ("subject", 260)))
        tree.pack(fill=tk.BOTH, expand=True, padx=14, pady=6)

        def refresh():
            for iid in tree.get_children():
                tree.delete(iid)
            for k, v in self.backend.get_all_overrides().items():
                d, p = k.split("-")
                tree.insert("", tk.END, values=(f"{sch.WEEKDAY_NAMES[int(d)]} 第{p}节", v))

        refresh()

        def do_clear_one():
            sel = tree.selection()
            if not sel:
                return
            idx = tree.index(sel[0])
            overrides = self.backend.get_all_overrides()
            k = list(overrides.keys())[idx]
            d, p = k.split("-")
            self.backend.override(int(d), int(p), "")
            refresh()
            self.ui.refresh_grid()
            self.ui._set_status("已清除调课")

        def do_clear_all():
            if not messagebox.askyesno("确认", "清除全部临时调课？", parent=self.win):
                return
            for k in list(self.backend.get_all_overrides().keys()):
                d, p = k.split("-")
                self.backend.override(int(d), int(p), "")
            refresh()
            self.ui.refresh_grid()
            self.ui._set_status("已清除全部临时调课")

        btn_row = tk.Frame(tab, bg=BG_PANEL)
        btn_row.pack(fill=tk.X, padx=14, pady=10)
        tk.Button(btn_row, text="🗑 清除所选", command=do_clear_one,
                  bg=BG_CELL, fg=FG_TEXT, activebackground=BG_CELL_ALT,
                  relief=tk.FLAT, font=("Microsoft YaHei UI", 10),
                  padx=12, pady=4, cursor="hand2").pack(side=tk.LEFT, padx=(0, 8))
        tk.Button(btn_row, text="✕ 清除全部", command=do_clear_all,
                  bg=BG_DANGER, fg=FG_ON_PRIMARY, activebackground=BTN_DANGER_HOVER,
                  relief=tk.FLAT, font=("Microsoft YaHei UI", 10),
                  padx=12, pady=4, cursor="hand2").pack(side=tk.LEFT)

    # ---- Tab: 云同步 ----
    def _tab_cloud(self, nb):
        from net.cloud_relay import config as relay_config, save_config, status as relay_status

        tab = tk.Frame(nb, bg=BG_PANEL)
        nb.add(tab, text="云同步")

        tk.Label(tab, text="Gitee 云端中继",
                 font=("Microsoft YaHei UI", 12, "bold"),
                 bg=BG_PANEL, fg=FG_ACCENT).pack(anchor=tk.W, padx=14, pady=(14, 2))
        tk.Label(tab,
                 text="手机与电脑不在同一 Wi-Fi 时，两端通过 Gitee 仓库交换数据。\n"
                      "数据先做 AES-GCM 加密再上传；密钥由两端模幂协商，不经过网络。",
                 font=("Microsoft YaHei UI", 9), bg=BG_PANEL, fg=FG_DIM,
                 justify=tk.LEFT).pack(anchor=tk.W, padx=14, pady=(0, 10))

        cfg = relay_config()
        form = tk.Frame(tab, bg=BG_PANEL)
        form.pack(padx=14, fill=tk.X)

        def row(label, value="", show=None):
            c = tk.Frame(form, bg=BG_PANEL)
            c.pack(fill=tk.X, pady=4)
            tk.Label(c, text=label, width=10, anchor="w", bg=BG_PANEL, fg=FG_TEXT,
                     font=("Microsoft YaHei UI", 10)).pack(side=tk.LEFT)
            e = tk.Entry(c, width=32, font=("Consolas", 10),
                         bg=BG_CELL, fg=FG_TEXT, insertbackground=FG_TEXT,
                         relief=tk.FLAT, show=show or "")
            e.insert(0, value)
            e.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=4)
            return e

        enabled_var = tk.BooleanVar(value=cfg["enabled"])
        tk.Checkbutton(form, text="启用云同步", variable=enabled_var,
                       bg=BG_PANEL, fg=FG_TEXT, selectcolor=BG_CELL,
                       activebackground=BG_PANEL, activeforeground=FG_TEXT,
                       font=("Microsoft YaHei UI", 10)).pack(anchor=tk.W, pady=(0, 6))
        e_repo = row("仓库", f'{cfg["owner"]}/{cfg["repo"]}')
        e_branch = row("分支", cfg["branch"])
        e_token = row("访问令牌", cfg["token"], show="●")

        tip = tk.Label(tab,
                       text="令牌在 Gitee「设置 → 私人令牌」生成，勾选 projects 权限。\n"
                            "手机端「设置」里填写同一仓库和令牌即可自动配对。",
                       font=("Microsoft YaHei UI", 9), bg=BG_PANEL, fg=FG_DIM,
                       justify=tk.LEFT)
        tip.pack(anchor=tk.W, padx=14, pady=(8, 4))

        msg = tk.Label(tab, text="", font=("Microsoft YaHei UI", 9),
                       bg=BG_PANEL, fg=FG_DIM, justify=tk.LEFT)
        msg.pack(anchor=tk.W, padx=14, pady=4)

        def refresh_status():
            if not self.win.winfo_exists():
                return
            st = relay_status()
            if not st.get("enabled"):
                # 刚保存的那 1~2 秒后台还没读到新配置，别误报成“未启用”
                now_cfg = relay_config()
                if now_cfg.get("enabled") and now_cfg.get("token"):
                    text, fg = "状态：正在启用…", FG_WARN
                else:
                    text, fg = "状态：未启用（或未填写令牌）", FG_WARN
            elif st.get("last_error"):
                text, fg = f'状态：异常 · {st["last_error"]}', FG_DANGER
            elif st.get("paired"):
                when = ""
                if st.get("uploaded_at"):
                    when = " · 最近上传 " + datetime.fromtimestamp(
                        st["uploaded_at"]).strftime("%H:%M:%S")
                text, fg = f'状态：已配对 · {st.get("repo", "")}{when}', FG_OK
            else:
                text, fg = "状态：等待手机端配对…", FG_WARN
            msg.config(text=text, fg=fg)
            self.win.after(2000, refresh_status)

        def do_save():
            raw_repo = e_repo.get().strip().strip("/")
            if "/" not in raw_repo:
                messagebox.showwarning("格式不对", "仓库请填成 用户名/仓库名，例如 lu-yuhan20140623/710",
                                       parent=self.win)
                return
            owner, repo = raw_repo.split("/", 1)
            save_config(
                enabled=bool(enabled_var.get()),
                owner=owner.strip(), repo=repo.strip(),
                branch=e_branch.get().strip() or "master",
                token=e_token.get().strip(),
            )
            msg.config(text="✓ 已保存，后台会自动重新连接", fg=FG_OK)

        tk.Button(tab, text="保存云同步设置", command=do_save,
                  bg=BG_IN_CLASS, fg=FG_ON_PRIMARY, activebackground=BTN_PRIMARY_HOVER,
                  relief=tk.FLAT, font=("Microsoft YaHei UI", 10, "bold"),
                  padx=14, pady=6, cursor="hand2").pack(anchor=tk.W, padx=14, pady=10)

        refresh_status()

    # ---- Tab: 手机绑定 ----
    def _tab_binding(self, nb):
        from net import cloud_api

        tab = tk.Frame(nb, bg=BG_PANEL)
        nb.add(tab, text="手机绑定")

        tk.Label(tab, text="官网后端", font=("Microsoft YaHei UI", 12, "bold"),
                 bg=BG_PANEL, fg=FG_ACCENT).pack(anchor=tk.W, padx=14, pady=(14, 2))
        tk.Label(tab,
                 text="这里输入的是「重置密钥确认设备」：只有这台手机能确认密钥重置，换绑需先输入教师密钥。\n"
                      "其他手机可以在手机端输入本机电脑 ID 自行订阅数据与作业，可添加多台、随时切换，\n"
                      "不会影响这里的确认设备；订阅设备同样需要电脑端在线才会收到数据。",
                 font=("Microsoft YaHei UI", 9), bg=BG_PANEL, fg=FG_DIM,
                 justify=tk.LEFT).pack(anchor=tk.W, padx=14, pady=(0, 10))

        cfg = cloud_api.config()
        form = tk.Frame(tab, bg=BG_PANEL)
        form.pack(fill=tk.X, padx=14)

        row = tk.Frame(form, bg=BG_PANEL)
        row.pack(fill=tk.X, pady=4)
        tk.Label(row, text="服务器", width=8, anchor="w", bg=BG_PANEL, fg=FG_TEXT,
                 font=("Microsoft YaHei UI", 10)).pack(side=tk.LEFT)
        e_base = tk.Entry(row, font=("Consolas", 10), bg=BG_CELL, fg=FG_TEXT,
                          insertbackground=FG_TEXT, relief=tk.FLAT)
        e_base.insert(0, cfg["base"])
        e_base.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=4)

        row2 = tk.Frame(form, bg=BG_PANEL)
        row2.pack(fill=tk.X, pady=4)
        tk.Label(row2, text="设备 ID", width=8, anchor="w", bg=BG_PANEL, fg=FG_TEXT,
                 font=("Microsoft YaHei UI", 10)).pack(side=tk.LEFT)
        dev_label = tk.Label(row2, text=cfg["device_id"] or "尚未注册",
                             font=("Consolas", 9), bg=BG_CELL, fg=FG_TEXT,
                             anchor="w", padx=6)
        dev_label.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=5)

        def copy_id():
            current = cloud_api.config()["device_id"]
            if not current:
                return
            self.win.clipboard_clear()
            self.win.clipboard_append(current)
            msg.config(text="✓ 设备 ID 已复制，发到手机即可绑定", fg=FG_OK)

        tk.Button(row2, text="复制", command=copy_id, bg=BG_CELL_ALT, fg=FG_TEXT,
                  relief=tk.FLAT, font=("Microsoft YaHei UI", 9), padx=8,
                  cursor="hand2").pack(side=tk.LEFT, padx=(6, 0))

        row_cls = tk.Frame(form, bg=BG_PANEL)
        row_cls.pack(fill=tk.X, pady=4)
        tk.Label(row_cls, text="班级 ID", width=8, anchor="w", bg=BG_PANEL, fg=FG_TEXT,
                 font=("Microsoft YaHei UI", 10)).pack(side=tk.LEFT)
        cls_label = tk.Label(row_cls,
                             text=(cloud_api.status().get("class_id") or "尚未生成"),
                             font=("Consolas", 10, "bold"), bg=BG_CELL,
                             fg=FG_ACCENT, anchor="w", padx=6)
        cls_label.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=5)

        def copy_class():
            cid = cloud_api.status().get("class_id") or ""
            if not cid:
                msg.config(text="班级 ID 还没生成，请先确认云同步已连上", fg=FG_WARN)
                return
            self.win.clipboard_clear()
            self.win.clipboard_append(cid)
            msg.config(text="✓ 班级 ID 已复制，发给老师和家长即可", fg=FG_OK)

        tk.Button(row_cls, text="复制", command=copy_class, bg=BG_CELL_ALT, fg=FG_TEXT,
                  relief=tk.FLAT, font=("Microsoft YaHei UI", 9), padx=8,
                  cursor="hand2").pack(side=tk.LEFT, padx=(6, 0))

        row3 = tk.Frame(form, bg=BG_PANEL)
        row3.pack(fill=tk.X, pady=4)
        tk.Label(row3, text="手机 ID", width=8, anchor="w", bg=BG_PANEL, fg=FG_TEXT,
                 font=("Microsoft YaHei UI", 10)).pack(side=tk.LEFT)
        e_phone = tk.Entry(row3, font=("Consolas", 10), bg=BG_CELL, fg=FG_TEXT,
                           insertbackground=FG_TEXT, relief=tk.FLAT)
        e_phone.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=4)
        bound_state = {"confirm": ""}

        status_label = tk.Label(tab, text="", font=("Microsoft YaHei UI", 9),
                                bg=BG_PANEL, fg=FG_DIM, justify=tk.LEFT,
                                wraplength=int(500 * dpi_scale(self.win)))
        status_label.pack(anchor=tk.W, padx=14, pady=(10, 4))

        tk.Label(tab, text="已绑定手机", font=("Microsoft YaHei UI", 10, "bold"),
                 bg=BG_PANEL, fg=FG_TEXT).pack(anchor=tk.W, padx=14, pady=(8, 2))
        phones_box = tk.Frame(tab, bg=BG_PANEL)
        phones_box.pack(fill=tk.X, padx=14)

        msg = tk.Label(tab, text="", font=("Microsoft YaHei UI", 9),
                       bg=BG_PANEL, fg=FG_DIM, justify=tk.LEFT)
        msg.pack(anchor=tk.W, padx=14, pady=4)

        def alive() -> bool:
            try:
                return bool(self.win.winfo_exists())
            except tk.TclError:
                return False

        def render_phones(phones):
            for child in phones_box.winfo_children():
                child.destroy()
            if not phones:
                tk.Label(phones_box, text="（暂无，在下面输入手机设备 ID 发起绑定）",
                         font=("Microsoft YaHei UI", 9), bg=BG_PANEL,
                         fg=FG_DIM).pack(anchor=tk.W, pady=2)
                return
            for item in phones:
                line = tk.Frame(phones_box, bg=BG_PANEL)
                line.pack(fill=tk.X, pady=2)
                role = item.get("memberRole") or ""
                subject = item.get("subject") or ""
                if role == "head" or item.get("confirm"):
                    tag = "班主任"
                elif role == "teacher":
                    tag = ("老师 · " + subject) if subject else "老师（未设科目）"
                elif role == "parent":
                    tag = "家长"
                else:
                    tag = "旧版设备"
                tk.Label(line, text=f'{item.get("name") or "手机"}  ·  {tag}',
                         font=("Microsoft YaHei UI", 9), bg=BG_PANEL,
                         fg=FG_OK if (role == "head" or item.get("confirm")) else FG_DIM,
                         anchor="w").pack(side=tk.LEFT, fill=tk.X, expand=True)
                tk.Button(line, text="解绑",
                          command=lambda pid=item["phoneId"]: do_revoke(pid),
                          bg=BG_CELL, fg=FG_DANGER, relief=tk.FLAT,
                          font=("Microsoft YaHei UI", 8), padx=6,
                          cursor="hand2").pack(side=tk.LEFT)

        def do_revoke(phone_id: str):
            def worker():
                try:
                    cloud_api.revoke_phone(phone_id)
                    text, fg = "✓ 已解绑，该手机立即失效", FG_OK
                except Exception as exc:
                    text, fg = f"解绑失败：{exc}", FG_DANGER
                if not alive():
                    return
                self.win.after(0, lambda: (msg.config(text=text, fg=fg), load_phones()))

            threading.Thread(target=worker, daemon=True).start()

        def do_bind():
            phone_id = e_phone.get().strip()
            if not phone_id:
                msg.config(text="请先填手机端设备 ID", fg=FG_WARN)
                return
            if phone_id == bound_state.get("confirm"):
                msg.config(text="这台手机已经绑定，无需重复绑定", fg=FG_OK)
                load_phones()
                return
            try:
                bound = int(cloud_api.status().get("phones") or 0) > 0
            except Exception:
                bound = False
            replace = False
            if bound:
                key = simpledialog.askstring(
                    "换绑验证", "本机已绑定手机，换绑需要输入教师密钥：",
                    show="*", parent=self.win)
                if key is None:
                    return
                if not auth.verify(key):
                    msg.config(text="教师密钥不正确，已取消换绑", fg=FG_DANGER)
                    return
                replace = True
            msg.config(text="正在发送绑定申请…", fg=FG_DIM)

            def worker():
                try:
                    data = cloud_api.bind_phone(phone_id, replace)
                except Exception as exc:
                    if alive():
                        self.win.after(0, lambda e=exc: msg.config(
                            text=f"✗ 绑定失败：{e}", fg=FG_DANGER))
                    return
                if data.get("status") == "approved":
                    if alive():
                        self.win.after(0, lambda: (
                            msg.config(text="✓ 这台手机之前已绑定，同步已恢复", fg=FG_OK),
                            load_phones()))
                    return
                rid = data.get("requestId") or ""
                if alive():
                    self.win.after(0, lambda: msg.config(
                        text="已发送，请在手机上点「同意」…（10 分钟内有效）",
                        fg=FG_ACCENT))
                deadline = time.time() + 600
                while alive() and time.time() < deadline:
                    time.sleep(2)
                    try:
                        st = cloud_api.bind_status(phone_id, rid).get("status")
                    except Exception:
                        continue
                    if st in ("approved", "denied", "expired"):
                        text, fg = {
                            "approved": ("✓ 手机已确认，绑定成功", FG_OK),
                            "denied": ("✗ 手机上拒绝了本次绑定", FG_DANGER),
                            "expired": ("✗ 申请已过期，请重新发起", FG_WARN),
                        }[st]
                        if alive():
                            self.win.after(0, lambda: (
                                msg.config(text=text, fg=fg),
                                st == "approved" and load_phones()))
                        return
                if alive():
                    self.win.after(0, lambda: msg.config(
                        text="等待超时，手机没有确认", fg=FG_WARN))

            threading.Thread(target=worker, daemon=True).start()

        def fill_phone_id(items):
            """绑定成功后把确认设备的 ID 显示在「手机 ID」栏，不再是一片空白。"""
            target = next(
                (p for p in items if p.get("confirm") or p.get("memberRole") == "head"),
                None,
            )
            if target is None and len(items) == 1:
                target = items[0]  # 只有一台手机时直接显示它
            pid = (target or {}).get("phoneId") or ""
            bound_state["confirm"] = pid
            current = e_phone.get().strip()
            if current and current != bound_state.get("auto"):
                return  # 用户手动输入的 ID，不覆盖
            if pid:
                if current != pid:
                    e_phone.delete(0, tk.END)
                    e_phone.insert(0, pid)
                bound_state["auto"] = pid
            else:
                if current:
                    e_phone.delete(0, tk.END)
                bound_state["auto"] = ""

        def load_phones():
            def worker():
                try:
                    phones = cloud_api.list_phones()
                    err = ""
                except Exception as exc:
                    phones, err = [], str(exc)
                if not alive():
                    return
                self.win.after(0, lambda ps=phones: (
                    render_phones(ps),
                    cls_label.config(text=(cloud_api.status().get("class_id") or "尚未生成")),
                    fill_phone_id(ps),
                    err and msg.config(text=f"读取手机列表失败：{err}", fg=FG_DANGER)))

            threading.Thread(target=worker, daemon=True).start()

        def do_save_base():
            base = e_base.get().strip().rstrip("/")
            if not base.startswith("http"):
                messagebox.showwarning("地址不对", "服务器地址要以 http:// 或 https:// 开头",
                                       parent=self.win)
                return
            cloud_api.save_config(base=base)
            msg.config(text="✓ 已保存，后台会自动重新连接", fg=FG_OK)

        def do_reset():
            if not messagebox.askyesno("重新注册",
                                       "将清空本机设备 ID 与密钥，已绑定手机全部失效。\n"
                                       "确定继续？", parent=self.win):
                return
            cloud_api.forget_binding()
            dev_label.config(text="尚未注册")
            msg.config(text="已清空，后台会自动重新注册新的设备 ID", fg=FG_WARN)
            load_phones()

        buttons = tk.Frame(tab, bg=BG_PANEL)
        buttons.pack(fill=tk.X, padx=14, pady=(8, 4))
        tk.Button(buttons, text="绑定这台手机", command=do_bind,
                  bg=BG_IN_CLASS, fg=FG_ON_PRIMARY, activebackground=BTN_PRIMARY_HOVER,
                  relief=tk.FLAT, font=("Microsoft YaHei UI", 9, "bold"),
                  padx=10, pady=5, cursor="hand2").pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(buttons, text="保存服务器地址", command=do_save_base,
                  bg=BG_CELL, fg=FG_TEXT, activebackground=BG_CELL_ALT,
                  relief=tk.FLAT, font=("Microsoft YaHei UI", 9),
                  padx=10, pady=5, cursor="hand2").pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(buttons, text="刷新手机列表", command=load_phones,
                  bg=BG_CELL, fg=FG_TEXT, activebackground=BG_CELL_ALT,
                  relief=tk.FLAT, font=("Microsoft YaHei UI", 9),
                  padx=10, pady=5, cursor="hand2").pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(buttons, text="重新注册本机", command=do_reset,
                  bg=BG_CELL, fg=FG_DANGER, activebackground=BG_CELL_ALT,
                  relief=tk.FLAT, font=("Microsoft YaHei UI", 9),
                  padx=10, pady=5, cursor="hand2").pack(side=tk.LEFT)

        def refresh_binding_status():
            if not alive():
                return
            st = cloud_api.status()
            now_cfg = cloud_api.config()
            if not now_cfg["device_id"]:
                dev_label.config(text="尚未注册")
            elif dev_label.cget("text") == "尚未注册":
                dev_label.config(text=now_cfg["device_id"])
            if st.get("reachable") and not st.get("last_error"):
                if st.get("mode") == "dual":
                    text, fg = (f"状态：官网后端在线 · Gitee 中继同时运行 · "
                                f"已绑定 {st.get('phones', 0)} 台手机", FG_OK)
                else:
                    text, fg = (f"状态：官网后端在线 · "
                                f"已绑定 {st.get('phones', 0)} 台手机", FG_OK)
            elif st.get("mode") == "gitee":
                from net.cloud_api import status as relay_status
                relay_st = relay_status()
                who = "已与手机配对" if relay_st.get("paired") else "等待手机端接入"
                text, fg = (f"状态：官网后端不可用，Gitee 中继兜底中（{who}）\n"
                            f"{st.get('last_error', '')}", FG_WARN)
            elif st.get("reachable"):
                text, fg = f'状态：后端报错 · {st["last_error"]}', FG_DANGER
            elif st.get("last_error"):
                text, fg = f'状态：官网后端不可达 · {st["last_error"]}', FG_WARN
            else:
                text, fg = "状态：等待后台服务启动…", FG_DIM
            status_label.config(text=text, fg=fg)
            self.win.after(2000, refresh_binding_status)

        render_phones([])
        load_phones()
        refresh_binding_status()

    def _tab_password(self, nb):
        tab = tk.Frame(nb, bg=BG_PANEL)
        nb.add(tab, text="密钥管理")

        tk.Label(tab, text="修改密钥",
                 font=("Microsoft YaHei UI", 12, "bold"),
                 bg=BG_PANEL, fg=FG_ACCENT).pack(anchor=tk.W, padx=14, pady=(14, 2))

        status_text = "当前密钥：默认（710），建议尽快修改" if auth.is_default() else "当前密钥：已自定义"
        status_fg = FG_WARN if auth.is_default() else FG_OK
        self._pw_status = tk.Label(tab, text=status_text, font=("Microsoft YaHei UI", 9),
                                   bg=BG_PANEL, fg=status_fg)
        self._pw_status.pack(anchor=tk.W, padx=14, pady=(0, 12))

        form = tk.Frame(tab, bg=BG_PANEL)
        form.pack(padx=14, pady=4, fill=tk.X)

        def row(parent, label):
            c = tk.Frame(parent, bg=BG_PANEL)
            c.pack(fill=tk.X, pady=4)
            tk.Label(c, text=label, width=12, anchor="w", bg=BG_PANEL, fg=FG_TEXT,
                     font=("Microsoft YaHei UI", 10)).pack(side=tk.LEFT)
            e = tk.Entry(c, show="●", width=28, font=("Consolas", 11),
                         bg=BG_CELL, fg=FG_TEXT, insertbackground=FG_TEXT, relief=tk.FLAT)
            e.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=4)
            return e

        e_old = row(form, "旧密钥")
        e_new = row(form, "新密钥")
        e_cnf = row(form, "确认新密钥")

        msg = tk.Label(tab, text="", font=("Microsoft YaHei UI", 10),
                       bg=BG_PANEL, fg=FG_DANGER)
        msg.pack(pady=(8, 4))

        def do_change():
            old = e_old.get().strip()
            new = e_new.get().strip()
            cnf = e_cnf.get().strip()
            if not old:
                msg.config(text="请输入旧密钥"); return
            if not new:
                msg.config(text="请输入新密钥"); return
            if len(new) < 1:
                msg.config(text="新密钥不能为空"); return
            if new != cnf:
                msg.config(text="两次输入的新密钥不一致"); return

            # 改密要等后台响应，放到后台线程做，避免界面卡住
            msg.config(text="正在提交…", fg=FG_DIM)
            save_btn.config(state=tk.DISABLED)
            result = {}

            def worker():
                try:
                    result["r"] = auth.change_password(old, new)
                except Exception as exc:
                    result["r"] = (False, f"提交失败：{exc}")

            def poll():
                if "r" not in result:
                    self.win.after(100, poll)
                    return
                ok, reason = result["r"]
                save_btn.config(state=tk.NORMAL)
                if ok:
                    msg.config(text="✓ 密钥已更新", fg=FG_OK)
                    for e in (e_old, e_new, e_cnf):
                        e.delete(0, tk.END)
                    # 只刷新状态文字：原先销毁整页再 nb.add 会多出一个空的“密钥管理”选项卡
                    if auth.is_default():
                        self._pw_status.config(text="当前密钥：默认（710），建议尽快修改", fg=FG_WARN)
                    else:
                        self._pw_status.config(text="当前密钥：已自定义", fg=FG_OK)
                else:
                    msg.config(text=f"✗ {reason}", fg=FG_DANGER)

            threading.Thread(target=worker, daemon=True).start()
            self.win.after(100, poll)

        save_btn = tk.Button(tab, text="💾 保存新密钥", command=do_change,
                             bg=BG_IN_CLASS, fg=FG_ON_PRIMARY, activebackground=BTN_PRIMARY_HOVER,
                             relief=tk.FLAT, font=("Microsoft YaHei UI", 10, "bold"),
                             padx=20, pady=6, cursor="hand2")
        save_btn.pack(pady=(10, 4))

        # ---- 手机号绑定：忘记密钥时凭手机号重置（无需验证码） ----
        from core import roles
        tk.Frame(tab, bg=BG_CELL, height=1).pack(fill=tk.X, padx=14, pady=(14, 10))
        phone_row = tk.Frame(tab, bg=BG_PANEL)
        phone_row.pack(fill=tk.X, padx=14, pady=2)
        tk.Label(phone_row, text="绑定手机号", width=12, anchor="w", bg=BG_PANEL,
                 fg=FG_TEXT, font=("Microsoft YaHei UI", 10)).pack(side=tk.LEFT)
        e_phone = tk.Entry(phone_row, width=26, font=("Consolas", 11), bg=BG_CELL,
                           fg=FG_TEXT, insertbackground=FG_TEXT, relief=tk.FLAT)
        e_phone.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=4)
        e_phone.insert(0, roles.get_phone())
        phone_msg = tk.Label(tab, text="用于教师端、学生端、值日生端忘记密钥时重置",
                             font=("Microsoft YaHei UI", 9), bg=BG_PANEL, fg=FG_DIM)
        phone_msg.pack(anchor=tk.W, padx=14, pady=(4, 2))

        def save_phone():
            ok, m = roles.set_phone(e_phone.get())
            phone_msg.config(text=("✓ " if ok else "✗ ") + m,
                             fg=FG_OK if ok else FG_DANGER)

        tk.Button(tab, text="📱 保存手机号", command=save_phone,
                  bg=BG_CELL, fg=FG_TEXT, activebackground=BG_CELL_ALT,
                  relief=tk.FLAT, font=("Microsoft YaHei UI", 10),
                  padx=16, pady=5, cursor="hand2").pack(pady=(4, 12))


class LanDialog:
    """局域网直连：显示手机访问地址；服务由常驻后台进程提供。"""

    def __init__(self, root):
        from net import lan_server
        self.lan = lan_server
        self.root = root

        self.win = tk.Toplevel(root)
        self.win.title("局域网连接 · 课程表")
        self.win.configure(bg=BG_MAIN)
        self.win.transient(root)
        self.win.grab_set()

        tk.Label(self.win, text="手机查看课表与积分",
                 font=("Microsoft YaHei UI", 14, "bold"),
                 bg=BG_MAIN, fg=FG_ACCENT).pack(pady=(18, 2))
        tk.Label(self.win, text="手机与电脑连接同一个 Wi-Fi，用手机浏览器打开下面的地址；\n"
                                "首次连接需要输入电脑 ID，并在电脑端确认一次",
                 font=("Microsoft YaHei UI", 9), bg=BG_MAIN, fg=FG_DIM,
                 justify=tk.CENTER).pack()

        self.status_label = tk.Label(self.win, text="", font=("Microsoft YaHei UI", 10),
                                     bg=BG_MAIN, fg=FG_DIM)
        self.status_label.pack(pady=(12, 6))

        box = tk.Frame(self.win, bg=BG_PANEL, highlightbackground=BG_CELL, highlightthickness=1)
        box.pack(fill=tk.X, padx=24)
        self.url_var = tk.StringVar()
        self.url_entry = tk.Entry(box, textvariable=self.url_var, font=("Consolas", 13),
                                  bg=BG_CELL, fg=FG_TEXT, readonlybackground=BG_CELL,
                                  relief=tk.FLAT, justify=tk.CENTER)
        self.url_entry.pack(fill=tk.X, padx=12, pady=12, ipady=6)
        self.url_entry.config(state="readonly")

        id_row = tk.Frame(self.win, bg=BG_MAIN)
        id_row.pack(fill=tk.X, padx=24, pady=(8, 0))
        tk.Label(id_row, text="电脑 ID", font=("Microsoft YaHei UI", 10, "bold"),
                 bg=BG_MAIN, fg=FG_TEXT).pack(side=tk.LEFT)
        self.pc_id_var = tk.StringVar(value=self.lan.lan_pc_id())
        pc_entry = tk.Entry(id_row, textvariable=self.pc_id_var, font=("Consolas", 11),
                            bg=BG_CELL, fg=FG_ACCENT, relief=tk.FLAT,
                            readonlybackground=BG_CELL, justify=tk.CENTER)
        pc_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=8, ipady=4)
        pc_entry.config(state="readonly")
        self._btn(id_row, "复制", self._copy_pc_id).pack(side=tk.LEFT)

        tk.Label(self.win, text="已授权设备（未授权的手机连不上，也不会占用实时推送）",
                 font=("Microsoft YaHei UI", 9), bg=BG_MAIN, fg=FG_DIM)\
            .pack(anchor=tk.W, padx=24, pady=(10, 2))
        self.dev_list = tk.Listbox(self.win, height=4, font=("Microsoft YaHei UI", 9),
                                   bg=BG_CELL, fg=FG_TEXT, relief=tk.FLAT,
                                   highlightthickness=0, selectbackground=BG_ACTIVE)
        self.dev_list.pack(fill=tk.X, padx=24)
        self._btn(self.win, "移除选中设备", self._remove_device).pack(pady=(6, 0))

        btns = tk.Frame(self.win, bg=BG_MAIN)
        btns.pack(pady=10)
        self._btn(btns, "复制地址", self._copy).pack(side=tk.LEFT, padx=4)
        self._btn(btns, "在电脑上预览", self._preview).pack(side=tk.LEFT, padx=4)
        self.start_btn = self._btn(btns, "启动后台服务", self._start, primary=True)
        self.start_btn.pack(side=tk.LEFT, padx=4)

        self.detail = tk.Label(self.win, text="", font=("Microsoft YaHei UI", 9),
                               bg=BG_MAIN, fg=FG_DIM, justify=tk.LEFT,
                               wraplength=int(470 * dpi_scale(self.win)))
        self.detail.pack(fill=tk.X, padx=24, pady=(10, 4))

        tk.Label(self.win,
                 text="提示：首次启动时若 Windows 弹出防火墙提示，请选择“允许访问”。\n"
                      "数据接口只读，但必须先完成配对；校园网内未授权设备一律拒绝。",
                 font=("Microsoft YaHei UI", 9), bg=BG_MAIN, fg=FG_WARN,
                 justify=tk.LEFT, wraplength=int(520 * dpi_scale(self.win))).pack(fill=tk.X, padx=24, pady=(4, 8))

        tk.Button(self.win, text="关闭", command=self.win.destroy,
                  bg=BG_CELL, fg=FG_TEXT, activebackground=BG_CELL_ALT,
                  relief=tk.FLAT, font=("Microsoft YaHei UI", 10),
                  padx=22, pady=6, cursor="hand2").pack(pady=(4, 16))

        center_window(self.win, root, 620, 640)
        self._refresh()

    def _btn(self, parent, text, cmd, primary=False):
        return tk.Button(parent, text=text, command=cmd,
                         bg=BG_IN_CLASS if primary else BG_CELL,
                         fg=FG_ON_PRIMARY if primary else FG_TEXT,
                         activebackground=BTN_PRIMARY_HOVER if primary else BG_CELL_ALT,
                         relief=tk.FLAT, font=("Microsoft YaHei UI", 10),
                         padx=14, pady=5, cursor="hand2")

    def _probe(self):
        """确认本机 8765 端口上是否已有服务在响应。"""
        import json
        import urllib.request
        try:
            with urllib.request.urlopen(
                    f"http://127.0.0.1:{self.lan.configured_port()}/api/ping",
                    timeout=1.5) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception:
            return None

    def _refresh(self):
        url = self.lan.base_url()
        self.url_var.set(url)
        info = self._probe()
        if info:
            self.status_label.config(
                text=f"● 服务运行中 · {info.get('class_name', '')} · 版本 {info.get('version', '')}",
                fg=FG_OK)
            self.start_btn.config(state=tk.DISABLED)
            self.detail.config(
                text=f"完整数据：{url}/api/snapshot\n"
                     f"实时推送：{url}/api/events（数据一有变化就下发）")
        else:
            self.status_label.config(text="○ 服务未启动（局域网由后台服务提供，可点“启动后台服务”）",
                                     fg=FG_WARN)
            self.start_btn.config(state=tk.NORMAL)
            self.detail.config(text="启动后，手机即可读取课表、当前课节、小组积分和卫生扣分。\n"
                                    "服务由常驻后台进程提供，关闭本窗口后手机仍可继续访问。")

        if self.lan.lan_ip().startswith("127."):
            self.detail.config(text=self.detail.cget("text") +
                               "\n未检测到局域网地址，请确认电脑已连接 Wi-Fi 或网线。")
        self._refresh_devices()

    def _refresh_devices(self):
        try:
            devices = self.lan.authorized_devices()
        except Exception:
            devices = []
        self.dev_list.delete(0, tk.END)
        self._devices = devices
        for item in devices:
            label = (f"{item.get('name') or '未命名设备'} · "
                     f"{item.get('device_id', '')[:12]} · {item.get('ip') or '-'}")
            self.dev_list.insert(tk.END, label)
        if not devices:
            self.dev_list.insert(tk.END, "（还没有已授权设备）")

    def _copy_pc_id(self):
        try:
            self.win.clipboard_clear()
            self.win.clipboard_append(self.pc_id_var.get())
            self.status_label.config(text="电脑 ID 已复制到剪贴板", fg=FG_ACCENT)
        except tk.TclError:
            pass

    def _remove_device(self):
        sel = self.dev_list.curselection()
        devices = getattr(self, "_devices", [])
        if not sel or sel[0] >= len(devices):
            return
        device_id = devices[sel[0]].get("device_id", "")
        if device_id and self.lan.remove_device(device_id):
            self.status_label.config(text="已移除该设备，下次连接需重新配对", fg=FG_WARN)
            self._refresh_devices()

    def _copy(self):
        try:
            self.win.clipboard_clear()
            self.win.clipboard_append(self.url_var.get())
            self.status_label.config(text="地址已复制到剪贴板", fg=FG_ACCENT)
        except tk.TclError:
            pass

    def _preview(self):
        import webbrowser
        webbrowser.open(self.url_var.get())

    def _start(self):
        # 局域网端口只由常驻后台进程提供，GUI 进程不绑定，避免关闭窗口后手机断连
        if self._probe():
            self._refresh()
            return
        from core import autostart
        ok, msg = autostart.start_backend()
        if not ok:
            messagebox.showwarning("局域网连接", msg, parent=self.win)
            return
        import time
        deadline = time.time() + 8
        while time.time() < deadline:
            if self._probe():
                self._refresh()
                return
            time.sleep(0.4)
        self._refresh()
        messagebox.showwarning(
            "局域网连接",
            f"后台服务已启动，但 {self.lan.configured_port()} 端口暂未响应。\n"
            "请稍等几秒后重新打开本窗口。",
            parent=self.win)


class AskPasswordDialog:
    """
    密码验证弹窗。
    用法：if AskPasswordDialog(parent, "请输入密钥").result: ...
    """

    def __init__(self, parent, prompt: str = "请输入密钥"):
        self.result = None
        self.win = tk.Toplevel(parent)
        self.win.title("密钥验证")
        self.win.configure(bg=BG_MAIN)
        self.win.transient(parent)
        self.win.grab_set()

        tk.Label(self.win, text="🔐 密钥验证", font=("Microsoft YaHei UI", 13, "bold"),
                 bg=BG_MAIN, fg=FG_ACCENT).pack(pady=(18, 4))
        tk.Label(self.win, text=prompt, font=("Microsoft YaHei UI", 10),
                 bg=BG_MAIN, fg=FG_TEXT).pack(pady=(0, 6))

        self.entry = tk.Entry(self.win, show="●", font=("Consolas", 12),
                              bg=BG_PANEL, fg=FG_TEXT, insertbackground=FG_TEXT, relief=tk.FLAT)
        self.entry.pack(padx=30, pady=6, fill=tk.X, ipady=5)
        self.entry.focus_set()
        self.entry.bind("<Return>", lambda e: self._ok())

        self.err = tk.Label(self.win, text="", font=("Microsoft YaHei UI", 9),
                            bg=BG_MAIN, fg=FG_DANGER)
        self.err.pack(pady=(0, 4))

        btn_row = tk.Frame(self.win, bg=BG_MAIN)
        btn_row.pack(pady=6)
        tk.Button(btn_row, text="确认", command=self._ok,
                  bg=BG_IN_CLASS, fg=FG_ON_PRIMARY, activebackground=BTN_PRIMARY_HOVER,
                  relief=tk.FLAT, font=("Microsoft YaHei UI", 10, "bold"),
                  padx=20, pady=4, cursor="hand2").pack(side=tk.LEFT, padx=(0, 10))
        tk.Button(btn_row, text="取消", command=self._cancel,
                  bg=BG_PANEL, fg=FG_TEXT, activebackground=BG_CELL,
                  relief=tk.FLAT, font=("Microsoft YaHei UI", 10),
                  padx=20, pady=4, cursor="hand2").pack(side=tk.LEFT)

        # 控件创建完之后再按内容自适应，避免高 DPI 下按钮被裁掉
        center_window(self.win, parent, 360, 190)

        self.win.wait_window()

    def _ok(self):
        pwd = self.entry.get()
        if auth.verify(pwd):
            self.result = True
            self.win.destroy()
        else:
            self.err.config(text="✗ 密钥不正确")
            self.entry.select_range(0, tk.END)
            self.entry.focus_set()

    def _cancel(self):
        self.result = False
        self.win.destroy()
