# -*- coding: utf-8 -*-
"""千问 Agent 插件窗口：选择执行目录、输入任务，实时显示思考与命令执行。"""

import json
import os
import queue
import threading
import traceback
import tkinter as tk
from tkinter import filedialog, messagebox
from tkinter.scrolledtext import ScrolledText

import ui as theme

from . import agent_core

FONT = "Microsoft YaHei UI"
MONO = "Consolas"


class QwenAgentWindow:
    def __init__(self, ctx):
        self.ctx = ctx
        self.q = queue.Queue()
        self.running = False
        self.worker = None
        self._closed = False

        parent = getattr(ctx, "app", None) or tk._default_root
        self.win = tk.Toplevel(parent)
        self.win.title("🤖 千问 Agent · 课程表")
        self.win.configure(bg=theme.BG_MAIN)
        self.win.geometry("1180x820")
        self.win.minsize(900, 640)
        theme.make_free_window(self.win)
        self.win.protocol("WM_DELETE_WINDOW", self._on_close)

        self._build()
        self.win.after(120, self._poll)
        self._append("首次使用建议先点「登录千问」（不登录也能运行，但登录后更稳定）。", "status")
        self._append("任务运行时会打开 Edge 窗口，验证码阶段可能短暂接管鼠标。", "status")

    # ---------------- 界面 ----------------
    def _build(self):
        header = tk.Frame(self.win, bg=theme.BG_MAIN)
        header.pack(fill=tk.X, padx=18, pady=(14, 4))
        tk.Label(header, text="千问 Agent", font=(FONT, 18, "bold"),
                 bg=theme.BG_MAIN, fg=theme.FG_ACCENT).pack(anchor="w")
        tk.Label(header,
                 text="把任务交给已登录的千问网页会话：千问按 JSON 协议请求命令，"
                      "插件在本机执行并把结果回传，直到任务完成。",
                 font=(FONT, 9), bg=theme.BG_MAIN, fg=theme.FG_DIM,
                 justify=tk.LEFT, anchor="w").pack(anchor="w", pady=(2, 0))
        tk.Label(header, text="⚠ 千问会请求在本机执行 cmd / powershell 命令，请确认任务与执行目录安全。",
                 font=(FONT, 9), bg=theme.BG_MAIN, fg=theme.FG_WARN,
                 justify=tk.LEFT, anchor="w").pack(anchor="w", pady=(2, 0))
        tk.Label(header, text="未登录也可以直接运行，但可能被风控拦截；建议先点「登录千问」，登录后更稳定。",
                 font=(FONT, 9), bg=theme.BG_MAIN, fg=theme.FG_DIM,
                 justify=tk.LEFT, anchor="w").pack(anchor="w", pady=(2, 0))

        # 执行目录
        config = tk.Frame(self.win, bg=theme.BG_PANEL)
        config.pack(fill=tk.X, padx=18, pady=(10, 6))
        line = tk.Frame(config, bg=theme.BG_PANEL)
        line.pack(fill=tk.X, padx=10, pady=8)
        tk.Label(line, text="执行目录", font=(FONT, 10), bg=theme.BG_PANEL,
                 fg=theme.FG_DIM).pack(side=tk.LEFT)
        self.cwd_var = tk.StringVar(
            value=self.ctx.settings.get("cwd") or agent_core.APP_DIR)
        self.cwd_entry = tk.Entry(line, textvariable=self.cwd_var, font=(FONT, 10),
                                  bg=theme.BG_CELL, fg=theme.FG_TEXT, relief=tk.FLAT,
                                  insertbackground=theme.FG_TEXT)
        self.cwd_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 8), ipady=4)
        self._button(line, "选择…", self._choose_dir).pack(side=tk.LEFT)

        # 任务
        task_box = tk.Frame(self.win, bg=theme.BG_MAIN)
        task_box.pack(fill=tk.X, padx=18, pady=(4, 0))
        tk.Label(task_box, text="任务内容", font=(FONT, 10, "bold"),
                 bg=theme.BG_MAIN, fg=theme.FG_TEXT).pack(anchor="w")
        self.task_text = tk.Text(task_box, height=6, wrap=tk.WORD, font=(FONT, 10),
                                 bg=theme.BG_CELL, fg=theme.FG_TEXT, relief=tk.FLAT,
                                 insertbackground=theme.FG_TEXT, padx=8, pady=6)
        self.task_text.pack(fill=tk.X, pady=(4, 0))

        # 操作按钮
        actions = tk.Frame(self.win, bg=theme.BG_MAIN)
        actions.pack(fill=tk.X, padx=18, pady=10)
        self.start_btn = self._button(actions, "运行任务", self._start_task, primary=True)
        self.start_btn.pack(side=tk.RIGHT)
        self.login_btn = self._button(actions, "登录千问", self._start_login)
        self.login_btn.pack(side=tk.RIGHT, padx=8)
        self.env_btn = self._button(actions, "环境检测", self._check_env)
        self.env_btn.pack(side=tk.RIGHT)
        self._button(actions, "清空日志", self._clear_log).pack(side=tk.LEFT, padx=(0, 8))
        self._button(actions, "打开数据目录", self._open_data_dir).pack(side=tk.LEFT)
        self._button(actions, "关闭", self._on_close).pack(side=tk.LEFT, padx=8)

        # 运行日志
        log_box = tk.Frame(self.win, bg=theme.BG_MAIN)
        log_box.pack(fill=tk.BOTH, expand=True, padx=18, pady=(0, 6))
        tk.Label(log_box, text="运行过程", font=(FONT, 10, "bold"),
                 bg=theme.BG_MAIN, fg=theme.FG_TEXT).pack(anchor="w")
        self.log = ScrolledText(log_box, height=16, wrap=tk.WORD, font=(MONO, 10),
                                bg=theme.BG_CELL, fg=theme.FG_TEXT, relief=tk.FLAT,
                                insertbackground=theme.FG_TEXT)
        self.log.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
        self.log.tag_config("status", foreground=theme.FG_DIM)
        self.log.tag_config("thought", foreground=theme.FG_ACCENT)
        self.log.tag_config("command", foreground="#c792ea", font=(MONO, 10, "bold"))
        self.log.tag_config("result", foreground=theme.FG_OK, font=(MONO, 10))
        self.log.tag_config("warning", foreground=theme.FG_WARN)
        self.log.tag_config("error", foreground=theme.FG_DANGER, font=(MONO, 10, "bold"))
        self.log.tag_config("done", foreground=theme.FG_OK, font=(MONO, 10, "bold"))
        self.log.configure(state=tk.DISABLED)

        # 最终结果
        result_box = tk.Frame(self.win, bg=theme.BG_MAIN)
        result_box.pack(fill=tk.X, padx=18, pady=(0, 6))
        tk.Label(result_box, text="最终结果", font=(FONT, 10, "bold"),
                 bg=theme.BG_MAIN, fg=theme.FG_TEXT).pack(anchor="w")
        self.result_text = ScrolledText(result_box, height=8, wrap=tk.WORD,
                                        font=(MONO, 10), bg=theme.BG_CELL,
                                        fg=theme.FG_TEXT, relief=tk.FLAT,
                                        insertbackground=theme.FG_TEXT)
        self.result_text.pack(fill=tk.X, pady=(4, 0))
        self.result_text.configure(state=tk.DISABLED)

        self.status_var = tk.StringVar(value="就绪")
        tk.Label(self.win, textvariable=self.status_var, font=(FONT, 9),
                 bg=theme.BG_MAIN, fg=theme.FG_DIM, anchor="w").pack(
            fill=tk.X, padx=18, pady=(0, 8))

        self.win.bind("<Escape>", lambda e: self._on_close())

    def _button(self, parent, text, command, primary=False):
        return tk.Button(parent, text=text, command=command, font=(FONT, 10),
                         bg=theme.FG_ACCENT if primary else theme.BG_CELL,
                         fg=theme.FG_ON_PRIMARY if primary else theme.FG_TEXT,
                         activebackground=theme.BG_CELL_ALT,
                         activeforeground=theme.FG_TEXT, relief=tk.FLAT,
                         padx=14, pady=5, cursor="hand2")

    # ---------------- 日志 ----------------
    def _append(self, text, tag=None):
        if self._closed:
            return
        self.log.configure(state=tk.NORMAL)
        self.log.insert(tk.END, text + "\n", tag)
        self.log.see(tk.END)
        self.log.configure(state=tk.DISABLED)

    def _set_result(self, text):
        if self._closed:
            return
        self.result_text.configure(state=tk.NORMAL)
        self.result_text.delete("1.0", tk.END)
        self.result_text.insert(tk.END, text)
        self.result_text.configure(state=tk.DISABLED)

    def _clear_log(self):
        self.log.configure(state=tk.NORMAL)
        self.log.delete("1.0", tk.END)
        self.log.configure(state=tk.DISABLED)
        self._set_result("")

    # ---------------- 按钮 ----------------
    def _choose_dir(self):
        path = filedialog.askdirectory(
            initialdir=self.cwd_var.get() or agent_core.APP_DIR,
            parent=self.win)
        if path:
            self.cwd_var.set(path)

    def _open_data_dir(self):
        try:
            agent_core.ensure_data_dir()
            os.startfile(agent_core.DATA_DIR)
        except Exception as exc:
            messagebox.showwarning("打开目录失败", str(exc), parent=self.win)

    def _set_running(self, running, status=""):
        self.running = running
        state = tk.DISABLED if running else tk.NORMAL
        for btn in (self.start_btn, self.login_btn, self.env_btn):
            btn.config(state=state)
        self.cwd_entry.config(state=state)
        if status:
            self.status_var.set(status)

    def _start_task(self):
        if self.running:
            return
        task = self.task_text.get("1.0", tk.END).strip()
        cwd = self.cwd_var.get().strip() or agent_core.APP_DIR
        if not task:
            messagebox.showwarning("任务为空", "请先输入任务内容", parent=self.win)
            return
        if not os.path.isdir(cwd):
            messagebox.showerror("目录不存在", f"执行目录不存在：{cwd}", parent=self.win)
            return

        # 未登录也允许运行，但先提示：登录后更稳定
        env = agent_core.probe_environment()
        if not env["logged_in_before"]:
            if not messagebox.askyesno(
                    "未登录千问",
                    "当前尚未登录千问。\n\n"
                    "不登录也可以直接运行，但可能被风控拦截，出现拒答、答非所问或不稳定。\n"
                    "建议先点「登录千问」，登录后更稳定。\n\n"
                    "仍要继续运行任务吗？", parent=self.win):
                self.status_var.set("已取消：建议先登录千问")
                return

        self.ctx.settings.update({"cwd": cwd})
        self._clear_log()
        self._set_running(True, "任务运行中…")
        self._append(f"任务：{task}", "status")
        self._append(f"执行目录：{cwd}", "status")

        def callback(event):
            self.q.put(event)

        def worker():
            try:
                result = agent_core.run_agent_task(task, cwd=cwd,
                                                   event_callback=callback)
                self.q.put({"type": "final", "result": result})
            except Exception:
                agent_core.log(traceback.format_exc())
                self.q.put({"type": "error", "message": traceback.format_exc()})
            finally:
                self.q.put({"type": "finished"})

        self.worker = threading.Thread(target=worker, daemon=True)
        self.worker.start()

    def _start_login(self):
        if self.running:
            return
        self._set_running(True, "等待登录…")
        self._append("正在打开千问网页，请在 Edge 窗口完成登录…", "status")

        def callback(event):
            self.q.put(event)

        def worker():
            try:
                from playwright.sync_api import sync_playwright
                with sync_playwright() as pw:
                    ok = agent_core.login_mode(pw, event_callback=callback)
                self.q.put({"type": "login_done", "ok": ok})
            except ImportError:
                self.q.put({"type": "error",
                            "message": "未安装 Playwright：请先执行 pip install playwright"})
            except Exception:
                agent_core.log(traceback.format_exc())
                self.q.put({"type": "error", "message": traceback.format_exc()})
            finally:
                self.q.put({"type": "finished"})

        self.worker = threading.Thread(target=worker, daemon=True)
        self.worker.start()

    def _check_env(self):
        info = agent_core.probe_environment()
        self._append("—— 环境检测 ——", "status")
        self._append(f"Playwright：{'已安装' if info['playwright'] else '未安装（pip install playwright）'}",
                     "result" if info["playwright"] else "warning")
        self._append(f"Microsoft Edge：{info['edge'] or '未找到'}",
                     "result" if info["edge"] else "warning")
        self._append(f"Cua Driver：{info['cua'] or '未找到（将使用系统输入模式）'}",
                     "result" if info["cua"] else "warning")
        self._append(f"登录配置目录：{info['profile']}"
                     f"（{'已存在' if info['logged_in_before'] else '尚未登录'}）",
                     "status")
        self._append(f"滑块轨迹库：{'已就绪' if info['tracks'] else '缺失 tracks.json'}",
                     "result" if info["tracks"] else "warning")

        lines = [
            f"Playwright：{'已安装' if info['playwright'] else '未安装'}",
            f"Microsoft Edge：{'已找到' if info['edge'] else '未找到'}",
            f"Cua Driver：{'已找到' if info['cua'] else '未找到（自动回退系统输入）'}",
            f"登录配置：{'已有登录记录' if info['logged_in_before'] else '尚未登录'}",
        ]
        if not info["playwright"]:
            lines.append("\n请先在程序使用的 Python 环境执行：\npip install playwright")
        messagebox.showinfo("环境检测", "\n".join(lines), parent=self.win)

    def _on_close(self):
        if self.running and not messagebox.askyesno(
                "任务进行中", "任务仍在运行，关闭窗口会中断界面显示，确定关闭吗？",
                parent=self.win):
            return
        self._closed = True
        try:
            self.win.destroy()
        except tk.TclError:
            pass

    # ---------------- 事件轮询 ----------------
    def _poll(self):
        if self._closed:
            return
        try:
            while True:
                self._handle_event(self.q.get_nowait())
        except queue.Empty:
            pass
        except tk.TclError:
            return
        try:
            self.win.after(120, self._poll)
        except tk.TclError:
            pass

    def _handle_event(self, event):
        kind = event.get("type")
        if kind == "status":
            msg = event.get("message", "")
            self._append(f"[状态] {msg}", "status")
            if msg:
                self.status_var.set(msg)
        elif kind == "thought":
            self._append(f"[思考] {event.get('text', '')}", "thought")
        elif kind == "command":
            self._append(
                f"[命令] {event.get('shell')}: {event.get('script', '')}\n"
                f"       目录: {event.get('cwd', '')}", "command")
        elif kind == "result":
            res = event.get("result", {}) or {}
            self._append(
                f"[结果] exit={res.get('exit_code')}\n"
                f"stdout:\n{res.get('stdout', '')}\n"
                f"stderr:\n{res.get('stderr', '')}", "result")
        elif kind == "warning":
            self._append(f"[提示] {event.get('message', '')}", "warning")
        elif kind == "error":
            msg = event.get("message") or (event.get("result", {}) or {}).get(
                "notes", "未知错误")
            self._append(f"[错误] {msg}", "error")
        elif kind == "done":
            result = event.get("result", {}) or {}
            self._append(f"[完成] {result.get('answer', '')}", "done")
        elif kind == "final":
            result = event.get("result", {}) or {}
            self._set_result(json.dumps(result, ensure_ascii=False, indent=2))
        elif kind == "login_done":
            if event.get("ok"):
                self._append("[登录] 登录完成，可以运行任务了。", "done")
            else:
                self._append("[登录] 未完成登录，请重试。", "warning")
        elif kind == "finished":
            self._set_running(False, "就绪")
