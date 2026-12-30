"""
课程表 · 客户端入口（四端独立启动）

四端各自独立 exe，可直接双开互不干扰：
    teacher ← launcher_main.py       教师端：主界面（需教师密钥）
    student ← launcher_student.py    学生端：学生只读门户（需学生密钥）
    duty    ← launcher_duty.py       值日生端：积分 / 卫生管理（需专用密钥）
    viewer  ← launcher_viewer.py     查看信息：免密只读

- 教师端开机自启检查并修正注册表，并负责自动更新、开机统计报表
- 本地 BackendService 线程（刷新右侧面板 + 网格高亮，不拉 overlay）
- overlay_window.py / 桌面悬浮球由 backend_service.py（独立常驻）负责拉起并保活
- 关闭时若本次改过系统时间会自动恢复北京时间
"""

import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

if __package__ in (None, ""):  # 被当作脚本直接运行时（python win/main.py），补上代码根目录
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# PyInstaller 打包后 Windows 默认 stdout 是 gbk，emoji print 会炸
if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
if sys.stderr and hasattr(sys.stderr, "reconfigure"):
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# 重启/静默安装用的 cmd 一律不开控制台窗口（否则会闪一个 ping 的黑框）
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

import tkinter as tk
from tkinter import messagebox

from core import autostart
from core import instance_guard
from core import time_debug
from update import update_checker
from win.backend import BackendService
from view.ui import ScheduleUI
from view.ui_theme import _apply_ttk_theme, enable_high_dpi

# UI 风格开关：True 使用新风格（ui_v2），False 回退旧版 ui.ScheduleUI
USE_NEW_UI = True
if USE_NEW_UI:
    from view.ui_v2 import ScheduleUIV2


def _cli_report(text: str, error: bool = False):
    """命令行结果反馈：开发模式打印到控制台，打包后（无控制台）弹窗。"""
    print(text)
    if not getattr(sys, "frozen", False):
        return
    try:
        if error:
            messagebox.showerror("课程表", text)
        else:
            messagebox.showinfo("课程表", text)
    except Exception:
        pass


def _handle_cli() -> bool:
    """命令行模式：查看版本/哈希、应用补丁，不启动界面。"""
    args = sys.argv[1:]
    if "--version" in args:
        from update import version_manager
        _cli_report(version_manager.describe())
        return True
    if "--apply-patch" in args:
        idx = args.index("--apply-patch")
        if idx + 1 >= len(args):
            _cli_report("用法：ClassSchedule.exe --apply-patch <补丁.zip>", error=True)
            return True
        from update import updater
        ok, msg = updater.apply_patch(args[idx + 1])
        _cli_report(("✅ " if ok else "❌ ") + msg, error=not ok)
        return True
    return False


# ---------- 自动更新 ----------
def _relaunch_main(delay: int = 3):
    """退出后重新启动主程序（先等本进程释放单实例互斥体）。"""
    exe = Path(sys.executable)
    cmd = f'cmd /c ping -n {delay} 127.0.0.1 >nul & start "" "{exe}"'
    try:
        subprocess.Popen(cmd, shell=True, cwd=str(exe.parent),
                         creationflags=_NO_WINDOW)
    except Exception as e:
        print(f"[课程表] 重启失败：{e}")


def _restart_after_update(pending: dict):
    """setup 由安装程序装完后自行拉起；renew 直接替换代码，需要这里重启主界面。"""
    if (pending or {}).get("kind") != "setup":
        _relaunch_main()


def _apply_pending_update(pending: dict) -> tuple:
    """应用后台下载好的 renew 补丁或 setup 安装包。

    返回 (ok, 提示信息)；ok 时调用方应立即退出，更新流程会自动重启程序。
    """
    if not getattr(sys, "frozen", False):
        return False, "开发模式下不应用更新"
    path = Path(str(pending.get("path", "")))
    version = pending.get("version", "")
    if not path.exists():
        update_checker.clear_pending()
        return False, "更新文件不存在，请重新下载"

    if pending.get("kind") == "setup":
        # 交给安装程序静默覆盖；等本进程退出后再安装，完成后拉起后台服务和主界面
        exe = Path(sys.executable)
        backend_exe = exe.parent / "ClassSchedule_Backend.exe"
        cmd = (f'cmd /c ping -n 4 127.0.0.1 >nul & '
               f'start /wait "" "{path}" /VERYSILENT /SUPPRESSMSGBOXES /CLOSEAPPLICATIONS /NORESTART & '
               f'start "" "{backend_exe}" & start "" "{exe}"')
        try:
            subprocess.Popen(cmd, shell=True, cwd=str(exe.parent),
                             creationflags=_NO_WINDOW)
        except Exception as e:
            return False, f"启动安装程序失败：{e}"
        update_checker.clear_pending()
        return True, f"正在安装 {version}，完成后会自动重启"

    # 增量补丁：先停后台服务，替换代码后再拉起
    from update import updater
    try:
        autostart.stop_backend()
    except Exception:
        pass
    ok, msg = updater.apply_patch(path)
    if ok:
        update_checker.clear_pending()
        try:
            autostart.start_backend()
        except Exception:
            pass
    return ok, msg


def _hide_close_button(win):
    """去掉标题栏关闭按钮（保留最小化）；任务栏关闭仍会发 WM_CLOSE 走取消逻辑。"""
    try:
        import ctypes
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        menu = ctypes.windll.user32.GetSystemMenu(hwnd, False)
        if menu:
            ctypes.windll.user32.DeleteMenu(menu, 0xF060, 0x00000000)  # SC_CLOSE
            ctypes.windll.user32.DrawMenuBar(hwnd)
    except Exception:
        pass


def _download_with_progress(root, manifest: dict, version: str) -> tuple:
    """下载更新并显示进度条；只保留最小化与取消，取消后保留断点。"""
    import queue
    from tkinter import ttk
    from view.ui_theme import BG_MAIN, BG_CELL, BG_CELL_ALT, FG_TEXT, FG_DIM

    win = tk.Toplevel(root)
    win.title(f"正在下载课程表 {version}")
    win.configure(bg=BG_MAIN)
    win.resizable(False, False)
    tk.Label(win, text=f"正在下载课程表 {version}…", bg=BG_MAIN, fg=FG_TEXT,
             font=("Microsoft YaHei UI", 12)).pack(padx=40, pady=(26, 8))
    bar = ttk.Progressbar(win, orient="horizontal", length=340,
                          mode="indeterminate", maximum=100)
    bar.pack(padx=40, pady=(0, 10))
    bar.start(12)
    tip = tk.Label(win, text="正在连接下载服务器…", bg=BG_MAIN, fg=FG_DIM,
                   font=("Microsoft YaHei UI", 9))
    tip.pack(padx=40, pady=(0, 14))
    cancelled = threading.Event()

    def request_cancel():
        if cancelled.is_set():
            return
        cancelled.set()
        try:
            cancel_btn.config(state="disabled", text="正在取消…")
            tip.config(text="已暂停下载，已下载部分会保留，下次启动可继续")
        except tk.TclError:
            pass

    btn_bar = tk.Frame(win, bg=BG_MAIN)
    btn_bar.pack(fill="x", padx=40, pady=(0, 20))
    cancel_btn = tk.Button(btn_bar, text="取消", command=request_cancel,
                           bg=BG_CELL, fg=FG_TEXT, activebackground=BG_CELL_ALT,
                           activeforeground=FG_TEXT, relief="flat",
                           font=("Microsoft YaHei UI", 9), padx=18, pady=4,
                           cursor="hand2")
    cancel_btn.pack(side="right")
    # 点 X、Alt+F4、任务栏“关闭”都只触发取消，不直接关闭进程
    win.protocol("WM_DELETE_WINDOW", request_cancel)
    win.update_idletasks()
    _hide_close_button(win)
    sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
    win.geometry(f"+{(sw - win.winfo_reqwidth()) // 2}+{(sh - win.winfo_reqheight()) // 3}")

    events = queue.Queue()
    result = {}

    def on_progress(done: int, total: int):
        events.put((done, total))

    def worker():
        try:
            result["r"] = update_checker.prepare(
                manifest, progress=on_progress, should_cancel=cancelled.is_set)
        except Exception as exc:
            result["r"] = (False, f"下载失败：{exc}")
        events.put(None)

    def poll():
        try:
            if not win.winfo_exists():
                return
        except tk.TclError:
            return
        latest = None
        finished = False
        while True:
            try:
                item = events.get_nowait()
            except queue.Empty:
                break
            if item is None:
                finished = True
                break
            latest = item
        if latest:
            done, total = latest
            if total > 0:
                pct = max(0, min(100, done * 100 // total))
                try:
                    if str(bar.cget("mode")) != "determinate":
                        bar.stop()
                        bar.configure(mode="determinate")
                except tk.TclError:
                    return
                bar["value"] = pct
                tip.config(text=f"{done / 1048576:.1f} / {total / 1048576:.1f} MB（{pct}%）")
            else:
                tip.config(text=f"已下载 {done / 1048576:.1f} MB")
        if finished:
            try:
                win.destroy()
            except tk.TclError:
                pass
            return
        win.after(100, poll)

    threading.Thread(target=worker, name="boot-update", daemon=True).start()
    win.after(100, poll)
    try:
        root.wait_window(win)
    except tk.TclError:
        pass
    return result.get("r", (False, "下载被中断"))


def _show_update_error(root, msg: str, release_url: str) -> bool:
    """更新失败：重试会真正重新下载（支持断点续传）。

    返回 True 表示已进入安装/重启流程，调用方应立即退出。
    """
    while True:
        retry = messagebox.askretrycancel(
            "自动更新失败",
            f"{msg}\n\n点「重试」继续下载（支持断点续传）；点「取消」打开发布页手动下载。",
            parent=root)
        if not retry:
            webbrowser.open(release_url or update_checker.manual_download_hint())
            return False

        try:
            root.config(cursor="watch")
            root.update_idletasks()
        except tk.TclError:
            pass
        try:
            manifest = update_checker.check(force=True)
            err = "" if manifest else "暂时没有可用的新版本"
        except Exception as exc:
            manifest, err = None, f"重新检查更新失败：{exc}"
        finally:
            try:
                root.config(cursor="")
            except tk.TclError:
                pass
        if not manifest:
            msg = err
            continue

        ok, text = _download_with_progress(
            root, manifest, str(manifest.get("version", "")))
        if not ok:
            if text == update_checker.CANCEL_MESSAGE:
                return False
            msg = text
            continue

        pending = update_checker.load_pending()
        if not pending:
            msg = "下载结果丢失"
            continue
        # 重试路径没有外部 backend 对象，先按 PID 结束后台，避免安装时文件被占用
        try:
            autostart.stop_backend()
        except Exception:
            pass
        ok2, msg2 = _apply_pending_update(pending)
        if ok2:
            print(f"[课程表] {msg2}")
            root.destroy()
            _restart_after_update(pending)
            return True
        msg = msg2


def _boot_update(root, backend) -> bool:
    """开机时处理自动更新：有待安装的直接装；发现新版本先询问再下载。

    返回 True 表示已进入安装/重启流程，调用方应立即退出。
    """
    if not getattr(sys, "frozen", False):
        return False

    pending = update_checker.load_pending()
    if pending:
        ok, msg = _apply_pending_update(pending)
        if ok:
            print(f"[课程表] {msg}")
            backend.stop()
            root.destroy()
            _restart_after_update(pending)
            return True
        update_checker.clear_pending()
        if _show_update_error(root, msg, update_checker.manual_download_hint()):
            return True
        return False

    try:
        manifest = update_checker.check(force=True)
    except Exception as exc:
        print(f"[课程表] 开机检查更新异常：{exc}")
        return False
    if not manifest:
        return False

    version = str(manifest.get("version", ""))
    notes = str(manifest.get("notes", "") or "").strip()
    text = f"课程表 {version} 已发布（当前 {update_checker.VERSION}）。"
    if notes:
        text += f"\n\n{notes}"
    text += "\n\n是否现在下载并安装？"
    if not messagebox.askyesno("发现新版本", text, parent=root):
        return False

    ok, msg = _download_with_progress(root, manifest, version)
    if not ok:
        if msg == update_checker.CANCEL_MESSAGE:
            return False
        if _show_update_error(root, msg, update_checker.manual_download_hint()):
            return True
        return False

    downloaded = update_checker.load_pending()
    if not downloaded:
        if _show_update_error(root, "更新文件丢失，请重试", update_checker.manual_download_hint()):
            return True
        return False
    ok, msg = _apply_pending_update(downloaded)
    if ok:
        print(f"[课程表] {msg}")
        backend.stop()
        root.destroy()
        _restart_after_update(downloaded)
        return True
    if _show_update_error(root, msg, update_checker.manual_download_hint(downloaded)):
        return True
    return False


# 四个独立入口：role -> (单实例互斥体名, 显示名)
ROLE_INFO = {
    "teacher": ("Teacher", "教师端"),
    "student": ("Student", "学生端"),
    "duty": ("Duty", "值日生端"),
    "viewer": ("Viewer", "查看信息"),
}


def _ensure_backend():
    """GUI 启动时确认后台常驻进程；不在就自动唤醒。"""
    try:
        if autostart.is_backend_running():
            print(f"[课程表] 后台服务运行中  PID={autostart.backend_pid()}")
            return
        ok, m = autostart.start_backend()
        print(f"[课程表] 后台服务未运行，{'已自动唤醒：' if ok else '唤醒失败：'}{m}")
    except Exception as exc:
        print(f"[课程表] 后台服务检查失败：{exc}")


def _boot_stats(root):
    """开机统计（前一工作日卫生，跨周加积分）+ 补做错过的定时重置。"""
    try:
        from view.hygiene import maybe_show_boot_report
        maybe_show_boot_report(root)
    except Exception as e:
        print(f"[课程表] 开机统计展示失败：{e}")
    try:
        from store import score_records
        for msg in score_records.run_scheduled_resets():
            print(f"[课程表] {msg}")
    except Exception as e:
        print(f"[课程表] 定时重置检查失败：{e}")


def _start_teacher(root, backend):
    """教师端：教师密钥 → 新风格主界面。"""
    from win import entry
    root.withdraw()
    if not entry.TeacherLoginDialog(root).ok:
        backend.stop()
        root.destroy()
        return

    ui = ScheduleUIV2(root, backend) if USE_NEW_UI else ScheduleUI(root, backend)
    root.deiconify()
    ui._system_time_modified = False   # 给关闭时恢复北京时间用

    def on_close():
        # 若调时间工具改过系统时间，关窗时恢复
        if (getattr(ui, "_system_time_modified", False)
                or getattr(root, "_system_time_modified", False)):
            try:
                messagebox.showinfo("恢复系统时间",
                                    "检测到系统时间已被临时修改，正在恢复为北京时间…",
                                    parent=root)
            except Exception:
                pass
            ok, m = time_debug.restore_beijing_time()
            if not ok:
                try:
                    messagebox.showwarning("恢复失败",
                                           f"系统时间恢复失败：{m}\n请手动同步时间。",
                                           parent=root)
                except Exception:
                    pass

        backend.stop()
        root.destroy()

    # 新风格无边框窗口的关闭（红点 / Alt+F4 / 系统关闭）统一走 on_close
    if hasattr(ui, "shell"):
        ui.shell.on_close = on_close
    root.protocol("WM_DELETE_WINDOW", on_close)

    print("[课程表] 教师端已启动 · 2026-2027 第一学期")
    try:
        root.mainloop()
    except KeyboardInterrupt:
        print("\n[课程表] 收到中断，正在退出…")
    finally:
        backend.stop()
        print("[课程表] 教师端已退出")


def _start_other(root, role: str):
    """学生端 / 值日生端 / 查看信息：登录（查看信息免密）后直接打开目标窗口。"""
    from win import entry
    payload = None
    if role == "student":
        d = entry.StudentLoginDialog(root)
        if not d.ok:
            root.destroy()
            return
        payload = {"sid": d.sid, "name": d.name, "cls": d.cls}
    elif role == "duty":
        d = entry.DutyLoginDialog(root)
        if not d.ok:
            root.destroy()
            return
        payload = {"duty": d.duty, "cls": d.cls}

    try:
        win = entry.open_target(root, role, payload)
    except Exception as e:
        messagebox.showerror("启动失败", f"{e}", parent=root)
        root.destroy()
        return

    # 父窗口是隐藏的 Tk 根窗口时，新建窗口可能被系统以最小化方式创建，
    # 延时恢复两次（部分环境首次恢复无效），确保打开即可见
    def _present():
        try:
            win.deiconify()
            win.state("normal")
            win.lift()
        except tk.TclError:
            pass

    root.after(250, _present)
    root.after(800, _present)
    print(f"[课程表] 已打开「{ROLE_INFO[role][1]}」")
    try:
        root.mainloop()
    except KeyboardInterrupt:
        pass


def run(role: str = "teacher"):
    """按角色启动入口：teacher / student / duty / viewer。"""
    if role not in ROLE_INFO:
        role = "teacher"
    mutex, label = ROLE_INFO[role]
    try:
        from core import touch_keyboard
        touch_keyboard.install_global()
    except Exception:
        pass
    if _handle_cli():
        return
    # 0. 单实例：同端已在运行时，把它带到前台后退出（四端使用各自互斥体，可同时打开）
    if not instance_guard.acquire(mutex):
        if not instance_guard.activate_all_windows():
            _cli_report(f"课程表 · {label}已经在运行，请勿重复打开。")
        return
    # 1. 开机自启注册由教师端负责（若缺失或指向错误脚本则自动修正为 backend_service.py）
    if role == "teacher":
        just_registered, msg = autostart.ensure_registered()
        if just_registered:
            print(f"[课程表] 自动注册开机自启：{msg}")
        else:
            print(f"[课程表] 开机自启：{msg}")

    threading.Thread(target=_ensure_backend, name="backend-wake", daemon=True).start()

    # 1.5 上次改过系统时间但没恢复（崩溃/断电/强杀）→ 启动时自动校正
    if time_debug.time_was_modified():
        print("[课程表] 上次修改的系统时间未恢复，正在后台尝试校正…")
        threading.Thread(target=time_debug.auto_restore_if_needed, daemon=True).start()

    # 2. 本地 backend 线程 —— 仅教师端需要（右侧面板和网格高亮刷新）
    #    overlay_window.py 的拉起由独立的 backend_service.py 负责
    backend = None
    if role == "teacher":
        backend = BackendService(tick_interval=0.5)
        backend.start()

    # 3. Tk 主窗口
    #    DPI 感知必须在创建窗口前设置，否则高分辨率屏上整体发虚
    enable_high_dpi()
    root = tk.Tk()
    enable_high_dpi(root)          # 按实际 DPI 调整字体缩放
    _apply_ttk_theme(root)
    try:
        from core import touch_scroll
        touch_scroll.install_global(root)  # 触摸屏：所有可滚动区域支持按住拖动滚动
    except Exception:
        pass
    root.withdraw()                # 弹窗期间不显示空白主窗

    if role == "teacher":
        # 自动更新与开机统计只在教师端执行，避免多端重复检查
        if _boot_update(root, backend):
            return
        _boot_stats(root)
        _start_teacher(root, backend)
    else:
        _start_other(root, role)


def main():
    run("teacher")


if __name__ == "__main__":
    main()
