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

import base64
import contextlib
import ctypes
import os
import subprocess
import sys
import tempfile
import threading
import time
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


# ---------- 自动更新窗口图标（官网总图标，非四端身份图标） ----------
# 由 assets/app.ico 提取 16/32/48 像素生成；renew 增量补丁只替换 app/*.py，
# 不会带安装根目录的 app.ico，故内嵌一份保证任何更新方式都能显示总图标。
_APP_ICON_B64 = (
    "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"
    "w9OpOKy6OWtJSYrKJA2ImKGhXGvg7NbME4xduiCPi89cjI5sDP0L27F62Rw1/pKzFuPhb1yJdw8XMVaq41+3v4Wh0aoSYnq0"
    "oTB653Wrcc6KXlUw6WG56vq++k07SHiHzIb0cfO3n8Jj2/cglTQmCqhm0jVBvtia8cmFg1CYT0Xx1c+ePeMewd1Prl2qflfq"
    "Dp544V1lcgqONAVAFZ41jge27sI3H/61+m4QnmkCbnSNIDKh0558Am8Mjqj2SauqjJ4r16z3NyFiJh7TsX3nAZx+3YN48I6P"
    "44R5OeUPatcIGvsSL791BBtvfxz7j5aV0zfXvBQISmUTV5x3Eq487yTsemdYlY5t6SiOFmoTCrIsF45PfVgPyxd3qHW/89Cv"
    "EM3Fg3p5GlHVeFwtM2Imm4pix84D+NN7/jOsiIKY3NDOjV9/EoOHCqp4mV6w0y+qxm5evwovvn4Yq/q7lbm0Z+Pom5NF1BBK"
    "KW3ZOHo7U1h5UhcqNVuZp+rBzaJkimIzunGzkYpChob+Bfmg0UsNJz/YdrL3JfNzqs0yHQKoimqsimsuWa66HO2ZGPYcGFPz"
    "7N43puqG90arKvuPlU3l0DT/oZEKervTWNibUwGkVY+UlMcjukYv7Y5DAMrfDBeuXoTdBwr49J0/x2nX/AMG7n9Rdaw/etpC"
    "+I43ZSH6Sosv6M1j4Noz8fhzb+MT5yzBL39zGGedMg/73iuqCq5QMZHPxFRjmIql0WIdyThhsSrWndEHq2ZPQJ1mhcajOkTN"
    "lns0oS+RCqzLWU2KtE0PfO3BX2HXOyM4crQIERHY+b1t2PrcWyprR+JTowU5MtW3i3pz+NtHXlYV1OPPvq1aj79+YwiJqI7D"
    "w2VYlodENCj853en8fxvDuGKc5fghV2HcPW6Zbh3y8tTzIhEoXVOmJeV7NSr/2nrnqHCRYzU17I/MZWqdUcxS9ifbJ00U6nb"
    "oUYIr7ToMTkubMtDMmEoITLJiHLUJGX48B1sdy6umgfzOlLYd6SEE+ZkMVysYfkJnXjs2bdh6E1hWcKDiGhL5mXvE51tqf8Y"
    "PFq+yPVsdjzvvVIJesknla0S0VubeEQP8VDLVjgiuoaYISZ2sR7G/GLVntDoSKGufIlyCCnn+dcOqTxBfhKsOTmnLyWL6xyL"
    "5+Se5hsvXf7TbEyrePSK4zjeRTRgxZRrs7QKJ4WY7OQpxwsVJTgFA6bCrGqRaAHuojP5AAlCuzUlIYL59AI4FeVDd9+y7ml+"
    "/Zq+vYvm5O8XRpzeVgY9jA+IZCgcndW7uCbc1Xg7Oj0D+9LzovEkXzgv/925aTbCPTnAP3nOiju6MmLQ5wahUxe/pcQgXQ8R"
    "vTcv3nj67ivvUe+JMQDcuGFx8SPL+tYnYsawI6mnId3jMacPilhQ8Tu21MWC7tTwzZeu2MgYKwzgLwPIuH79Zm3Llg3e+tu3"
    "rtr17tijB4ZrvZ5dg8bgMa58g4XgZtYVWlLzfwuONV62uB++H1T5B5wLI46+ztie6y4+ZeMXNyx/af3mzdqWDRu8iakaQmzb"
    "sbv99vtfu/XgkeINxZqTsV1XdQ08zw2TSYvVwhpgBo8TrYhp/MpjjWMKXzFNA9eEikSpuBha2J3/+2fuueLbjLFig9eZugj/"
    "QEHZ7KfPD/Y/9Iu31r+8e2il67inGAJ9ZdORYZ09RXtUqOvUCgmZoCF2+E6BUQnY3EoEg/K08DtBaZf+ukPAMPybRyJCBSgf"
    "zKbir/Z0pJ+6/rJVWy5f3X2EZmn8t6Mx3/8Atp4PxtvfjgAAAAAASUVORK5CYII="
)

_WM_SETICON = 0x0080
_ICON_SMALL, _ICON_BIG = 0, 1
_IMAGE_ICON, _LR_LOADFROMFILE = 1, 0x0010


def _app_icon_path() -> Path:
    """官网总图标 app.ico；绝不取 teacher/student/duty/viewer 四个身份图标。"""
    from core import paths
    root = paths.app_root()
    candidates = [
        root / "app.ico",                     # 安装包根目录（build_exe.py / setup.iss）
        root / "assets" / "app.ico",          # 源码开发态
        paths.code_root() / "assets" / "app.ico",
    ]
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass:
            candidates.append(Path(meipass) / "assets" / "app.ico")
    for p in candidates:
        try:
            if p.is_file():
                return p
        except OSError:
            pass
    cache = Path(tempfile.gettempdir()) / "ClassSchedule_app_icon.ico"
    try:
        if not cache.is_file():
            cache.write_bytes(base64.b64decode(_APP_ICON_B64))
        return cache
    except Exception:
        return Path("")


def _win_user32():
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    u32.GetParent.argtypes = [ctypes.c_void_p]
    u32.GetParent.restype = ctypes.c_void_p
    u32.LoadImageW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p,
                               ctypes.c_uint, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    u32.LoadImageW.restype = ctypes.c_void_p
    u32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                 ctypes.c_size_t, ctypes.c_void_p]
    u32.SendMessageW.restype = ctypes.c_size_t
    return u32


def _toplevel_hwnd(win, u32=None) -> int:
    try:
        win.update_idletasks()
        u32 = u32 or _win_user32()
        return int(u32.GetParent(int(win.winfo_id()))) or int(win.winfo_id())
    except Exception:
        return 0


def _set_update_window_icon(win):
    """把更新窗口的标题栏与任务栏图标都设为官网总图标 app.ico。"""
    path = _app_icon_path()
    if not path:
        return
    try:
        win.iconbitmap(str(path))
    except tk.TclError:
        pass
    if os.name != "nt":
        return
    try:
        u32 = _win_user32()
        hwnd = _toplevel_hwnd(win, u32)
        if not hwnd:
            return
        for px, which in ((16, _ICON_SMALL), (32, _ICON_BIG), (48, _ICON_BIG)):
            hicon = u32.LoadImageW(None, str(path), _IMAGE_ICON, px, px, _LR_LOADFROMFILE)
            if hicon:
                u32.SendMessageW(hwnd, _WM_SETICON, which, hicon)
    except Exception:
        pass


@contextlib.contextmanager
def _update_icon_scope(root):
    """自动更新期间把所有更新窗口（含确认/错误弹窗）统一切到官网总图标。

    退出时恢复根窗口默认图标，让四端主界面仍显示各自的身份图标。
    """
    if os.name != "nt" or not _app_icon_path():
        yield
        return
    saved = None
    try:
        u32 = _win_user32()
        hwnd = _toplevel_hwnd(root, u32)
        if hwnd:
            saved = (u32.SendMessageW(hwnd, _WM_SETICON, _ICON_BIG, 0),
                     u32.SendMessageW(hwnd, _WM_SETICON, _ICON_SMALL, 0))
        root.iconbitmap(str(_app_icon_path()))
        yield
    finally:
        try:
            if saved is not None:
                u32 = _win_user32()
                hwnd = _toplevel_hwnd(root, u32)
                u32.SendMessageW(hwnd, _WM_SETICON, _ICON_BIG, saved[0])
                u32.SendMessageW(hwnd, _WM_SETICON, _ICON_SMALL, saved[1])
        except Exception:
            pass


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


def _show_busy_update(root, title: str, headline: str, note: str, work,
                      min_seconds: float = 1.0) -> tuple:
    """耗时更新操作的动态等待窗口：持续显示「正在解压…」与滚动进度条。

    work() 在后台线程执行（C++ 解压/校验会释放 GIL），主线程保持刷新动画与
    已用时，避免长时间无变化让人误以为卡死。结束前至少展示 min_seconds，防止闪屏。
    """
    from tkinter import ttk
    from view.ui_theme import BG_MAIN, FG_TEXT, FG_DIM, center_window

    win = tk.Toplevel(root)
    win.title(title)
    win.configure(bg=BG_MAIN)
    win.resizable(False, False)
    _set_update_window_icon(win)
    head = tk.Label(win, text=f"{headline}…", bg=BG_MAIN, fg=FG_TEXT,
                    font=("Microsoft YaHei UI", 13, "bold"))
    head.pack(padx=44, pady=(30, 10))
    bar = ttk.Progressbar(win, orient="horizontal", length=360,
                          mode="indeterminate", maximum=100)
    bar.pack(padx=44, pady=(0, 12))
    bar.start(10)
    tip = tk.Label(win, text=f"{note}…", bg=BG_MAIN, fg=FG_DIM,
                   font=("Microsoft YaHei UI", 9))
    tip.pack(padx=44, pady=(0, 28))
    # 解压/安装不允许中途中断，关闭按钮与任务栏关闭一律忽略
    win.protocol("WM_DELETE_WINDOW", lambda: None)
    center_window(win, root, 440, 210)
    _hide_close_button(win)

    start = time.monotonic()
    done = threading.Event()
    result = {}

    def worker():
        try:
            result["r"] = work()
        except Exception as exc:
            result["r"] = (False, f"更新失败：{exc}")
        finally:
            done.set()

    def tick():
        try:
            if not win.winfo_exists():
                return
        except tk.TclError:
            return
        elapsed = time.monotonic() - start
        dots = "." * (1 + int(elapsed * 2) % 3)
        try:
            head.config(text=f"{headline}{dots}")
            tip.config(text=f"{note}，已用时 {int(elapsed)} 秒，请勿关闭窗口")
        except tk.TclError:
            return
        if done.is_set() and elapsed >= min_seconds:
            try:
                bar.stop()
                win.destroy()
            except tk.TclError:
                pass
            return
        win.after(100, tick)

    threading.Thread(target=worker, name="boot-update-apply", daemon=True).start()
    win.after(100, tick)
    try:
        root.wait_window(win)
    except tk.TclError:
        pass
    return result.get("r", (False, "更新被中断"))


def _apply_pending_update(root, pending: dict) -> tuple:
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
        def do_install():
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

        return _show_busy_update(
            root, f"正在更新课程表 {version}", "正在安装更新",
            "准备静默安装并自动重启", do_install, min_seconds=1.2)

    # 增量补丁：后台线程解压、备份、校验并替换，界面持续显示「正在解压…」
    def do_patch():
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

    return _show_busy_update(
        root, f"正在更新课程表 {version}", "正在解压更新包",
        "正在解压、校验并替换程序文件", do_patch, min_seconds=1.0)


def _hide_close_button(win):
    """去掉标题栏关闭按钮（保留最小化）；任务栏关闭仍会发 WM_CLOSE 走取消逻辑。"""
    try:
        win.update_idletasks()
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
    from view.ui_theme import BG_MAIN, BG_CELL, BG_CELL_ALT, FG_TEXT, FG_DIM, center_window

    win = tk.Toplevel(root)
    win.title(f"正在下载课程表 {version}")
    win.configure(bg=BG_MAIN)
    win.resizable(False, False)
    _set_update_window_icon(win)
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
    center_window(win, root, 420, 220)
    _hide_close_button(win)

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
            root, manifest, update_checker.remote_render_version(manifest)
            or str(manifest.get("version", "")))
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
        ok2, msg2 = _apply_pending_update(root, pending)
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

    with _update_icon_scope(root):
        pending = update_checker.load_pending()
        if pending:
            ok, msg = _apply_pending_update(root, pending)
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
        render = update_checker.remote_render_version(manifest)
        notes = str(manifest.get("notes", "") or "").strip()
        local = update_checker.local_versions()
        cur_engine = str(local.get("engine") or update_checker.VERSION)
        cur_render = str(local.get("render") or update_checker.RENDER_VERSION)
        cmp_info = update_checker.compare_versions(manifest)
        if cmp_info.get("engine_newer"):
            change_label = "引擎版本更新"
        else:
            change_label = "界面/构建更新"
        text = (f"课程表 {version}（渲染 {render}）已发布，"
                f"当前 {cur_engine}（渲染 {cur_render}）——{change_label}。")
        if notes:
            text += f"\n\n{notes}"
        text += "\n\n是否现在下载并安装？"
        if not messagebox.askyesno("发现新版本", text, parent=root):
            return False

        ok, msg = _download_with_progress(root, manifest, render or version)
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
        ok, msg = _apply_pending_update(root, downloaded)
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
