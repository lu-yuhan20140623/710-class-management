"""
课程表后台常驻服务（进程独立运行，不靠 GUI 存活）
- 启动方式：pythonw.exe backend_service.py   （无控制台窗口）
- 职责：每秒刷新课节状态，在进入倒计时窗口时唤起 overlay 全屏窗口，离开时关闭
- 同时负责拉起桌面悬浮球进程并保活（悬浮球由此进程常驻，不随主界面退出）
- 与设置面板 (main.py) 通过共享的 json 文件通信，零 IPC
"""

import os
import sys
import time
import json
import signal
import subprocess
import threading
from pathlib import Path
from datetime import datetime

if __package__ in (None, ""):  # 被当作脚本直接运行时，把代码根目录放进 sys.path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from store import schedule_core as sch
from core import auth
from core import instance_guard
from core import paths
from store import score_records
from net import lan_server
from net import cloud_api
from store import homework
from update import update_checker

APP_DIR = paths.app_root()
if getattr(sys, "frozen", False):
    OVERLAY_SCRIPT = APP_DIR / "ClassSchedule_Overlay.exe"
    BALL_SCRIPT = APP_DIR / "ClassSchedule_Ball.exe"
    HOMEWORK_SCRIPT = APP_DIR / "ClassSchedule_Homework.exe"
else:
    OVERLAY_SCRIPT = paths.code_root() / "win" / "overlay_window.py"
    BALL_SCRIPT = paths.code_root() / "win" / "floating_ball_service.py"
    HOMEWORK_SCRIPT = paths.code_root() / "win" / "homework_overlay.py"
PID_FILE = APP_DIR / ".backend.pid"    # 自己的 PID 文件（可选）
LOG_FILE = APP_DIR / "backend.log"     # 简易日志
HOMEWORK_SHOWN = APP_DIR / "homework_shown.json"   # 记录今天是否已弹过作业
# 子进程一律隐藏控制台，避免启动/结束时闪黑窗
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ---------- 日志 ----------
def log(msg: str):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line, flush=True)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


# ---------- PID 文件 ----------
def write_pid():
    try:
        PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
    except Exception:
        pass


def clean_pid():
    try:
        if PID_FILE.exists() and PID_FILE.read_text().strip() == str(os.getpid()):
            PID_FILE.unlink()
    except Exception:
        pass


def is_already_running() -> bool:
    """PID 文件存在且里面那个 PID 的进程还活着。"""
    try:
        if not PID_FILE.exists():
            return False
        from net.ball_bridge import pid_alive
        return pid_alive(int(PID_FILE.read_text().strip()))
    except (ValueError, OSError):
        return False
    except Exception:
        return False


# ---------- Overlay 进程管理 ----------
# 策略：上课/预备铃期间常驻，每轮 poll 一次；窗口被误关后 5 秒内自动重新拉起
overlay_proc: subprocess.Popen | None = None
OVERLAY_RESTART_GAP = 5.0
_overlay_last_try = 0.0


def _child_cmd(script: Path) -> list:
    """子进程启动命令：打包后直接跑 exe，开发模式用 pythonw 跑脚本。"""
    if getattr(sys, "frozen", False):
        return [str(script)]
    import shutil
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.exists(pyw):
        pyw = shutil.which("pythonw.exe") or shutil.which("pythonw") or sys.executable
    return [pyw, str(script)]


def ensure_overlay():
    """倒计时窗口探活：进程不在就重新拉起（最短间隔 5 秒，避免反复闪窗）。"""
    global overlay_proc, _overlay_last_try
    if overlay_proc is not None and overlay_proc.poll() is None:
        return
    if overlay_proc is not None:
        log(f"overlay 进程已退出（code={overlay_proc.returncode}），准备重启")
        overlay_proc = None
    if time.time() - _overlay_last_try < OVERLAY_RESTART_GAP:
        return
    _overlay_last_try = time.time()
    try:
        overlay_proc = subprocess.Popen(_child_cmd(OVERLAY_SCRIPT), cwd=str(APP_DIR),
                                         creationflags=_NO_WINDOW)
        log(f"overlay 已启动  PID={overlay_proc.pid}")
    except Exception as e:
        log(f"spawn overlay 失败: {e}")
        overlay_proc = None


def kill_overlay():
    """关掉 overlay 进程。用 taskkill /F（最可靠）。"""
    global overlay_proc
    if overlay_proc is None:
        return
    try:
        subprocess.run(
            ["taskkill", "/F", "/PID", str(overlay_proc.pid), "/T"],
            capture_output=True, timeout=5, creationflags=_NO_WINDOW,
        )
        log(f"overlay 已终止  PID={overlay_proc.pid}")
    except Exception as e:
        log(f"kill overlay 异常: {e}")
    overlay_proc = None


# ---------- 作业弹窗 ----------
# 晚辅开始时把当天作业全屏展示一次；同一天只弹一次（状态记在 homework_shown.json）
homework_proc: subprocess.Popen | None = None


def _homework_shown_today(day: str) -> bool:
    try:
        with open(HOMEWORK_SHOWN, "r", encoding="utf-8") as f:
            return str(json.load(f).get("date") or "") == day
    except (OSError, ValueError):
        return False


def _mark_homework_shown(day: str):
    try:
        with open(HOMEWORK_SHOWN, "w", encoding="utf-8") as f:
            json.dump({"date": day}, f, ensure_ascii=False)
    except OSError:
        pass


def ensure_homework(info: dict):
    """晚辅开始时（当天）弹一次作业窗口；没有作业就不弹。"""
    global homework_proc
    now = datetime.now()
    if info.get("day", -1) < 0 or info.get("disabled"):
        return
    if now.time() < getattr(sch, "EVENING_START", sch.SCHOOL_END):
        return
    day = now.strftime("%Y-%m-%d")
    if _homework_shown_today(day):
        return
    if not homework.today_items():
        return
    if homework_proc is not None and homework_proc.poll() is None:
        return
    _mark_homework_shown(day)
    try:
        homework_proc = subprocess.Popen(_child_cmd(HOMEWORK_SCRIPT), cwd=str(APP_DIR),
                                         creationflags=_NO_WINDOW)
        log(f"作业窗口已启动  PID={homework_proc.pid}")
    except Exception as e:
        log(f"spawn 作业窗口失败: {e}")
        homework_proc = None


def kill_homework():
    global homework_proc
    if homework_proc is None:
        return
    try:
        subprocess.run(["taskkill", "/F", "/PID", str(homework_proc.pid), "/T"],
                       capture_output=True, timeout=5, creationflags=_NO_WINDOW)
    except Exception:
        pass
    homework_proc = None


# ---------- 悬浮球进程管理 ----------
# 与 overlay 不同：悬浮球要「保持常驻」，所以每轮 poll 一次，窗口被关掉几秒后自动拉起
ball_proc: subprocess.Popen | None = None
BALL_RESTART_GAP = 5.0
_ball_last_try = 0.0


def ensure_ball():
    """悬浮球进程不在就拉起（最短间隔 5 秒，避免反复闪窗）。"""
    global ball_proc, _ball_last_try
    if ball_proc is not None and ball_proc.poll() is None:
        return
    if ball_proc is not None:
        log(f"ball 进程已退出（code={ball_proc.returncode}），准备重启")
        ball_proc = None
    if time.time() - _ball_last_try < BALL_RESTART_GAP:
        return
    _ball_last_try = time.time()
    try:
        ball_proc = subprocess.Popen(_child_cmd(BALL_SCRIPT), cwd=str(APP_DIR),
                                     creationflags=_NO_WINDOW)
        log(f"ball 已启动  PID={ball_proc.pid}")
    except Exception as e:
        log(f"spawn ball 失败: {e}")


def kill_ball():
    """backend 退出时一并关掉悬浮球（没人保活就没有存在的意义）。"""
    global ball_proc
    if ball_proc is None:
        return
    try:
        subprocess.run(
            ["taskkill", "/F", "/PID", str(ball_proc.pid), "/T"],
            capture_output=True, timeout=5, creationflags=_NO_WINDOW,
        )
        log(f"ball 已终止  PID={ball_proc.pid}")
    except Exception as e:
        log(f"kill ball 异常: {e}")
    ball_proc = None


# ---------- 自动更新（开机自启时检查） ----------
def _update_worker():
    """开机检查一次，之后每 6 小时检查；只检查不下载，下载由主界面显示进度。"""
    first = True
    while running:
        try:
            manifest = update_checker.check(force=first)
            if manifest:
                log(f"发现新版本 {manifest.get('version')}")
        except Exception as e:
            log(f"更新检查异常: {e}")
        first = False
        # 每 6 小时检查一次（update_checker 内部还有节流）
        time.sleep(6 * 3600)


def start_update_worker():
    threading.Thread(target=_update_worker, name="update-check", daemon=True).start()


# ---------- 主循环 ----------
running = True


def handle_sigterm(signum, frame):
    global running
    log("收到退出信号，正在停机…")
    running = False


def main():
    global running

    # 防重复启动（命名互斥体，不依赖 PID 文件是否及时写入）
    if not instance_guard.acquire("Backend"):
        log("已有 backend 实例在运行，退出。")
        sys.exit(0)
    if is_already_running():
        log("已有 backend 实例在运行，退出。")
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_sigterm)
    signal.signal(signal.SIGTERM, handle_sigterm)

    write_pid()
    log(f"backend 启动  PID={os.getpid()}")
    start_update_worker()

    # 锁定密码文件：其他进程只能读，写/删/改名全部拒绝
    ok, lock_msg = auth.lock_password_file()
    log(f"密码文件锁定：{lock_msg}")
    if not ok:
        log("警告：密码文件未能锁定，改密请求仍会由本进程处理")

    prev_state_key = None
    prev_should_have = False
    reset_check_gap = 20.0       # 每 20 秒检查一次是否到了卫生/积分重置时间
    last_reset_check = 0.0

    # 局域网直连：手机端通过 http://<本机IP>:8765 读取并订阅数据
    # 端口被主界面临时占用时，每 30 秒重试一次，等它退出后接管
    lan_ready = False
    last_lan_try = 0.0
    last_lan_msg = ""

    try:
        while running:
            # 每次循环都检查一次改密请求（GUI 不直接写密码文件）
            try:
                auth.process_password_requests()
            except Exception as e:
                log(f"处理改密请求异常: {e}")

            # 悬浮球常驻：不依赖上课状态，进程不在了就重新拉起
            ensure_ball()

            # 局域网直连服务：手机可实时读取课表 / 积分 / 卫生
            if not lan_ready and time.time() - last_lan_try >= 30:
                last_lan_try = time.time()
                lan_ready, lan_msg, lan_url = lan_server.start()
                if lan_msg != last_lan_msg:
                    log(f"局域网服务：{lan_msg}  {lan_url}")
                    last_lan_msg = lan_msg

            # 云同步：优先官网后端（Netlify），不可达时自动回退 Gitee 中继
            cloud_api.start(log)

            # 定时重置：卫生每天中午 12:00，积分每周一中午 12:00（重置前归档 XLSX）
            if time.time() - last_reset_check >= reset_check_gap:
                last_reset_check = time.time()
                try:
                    for msg in score_records.run_scheduled_resets():
                        log(msg)
                except Exception as e:
                    log(f"定时重置异常: {e}")

            try:
                info = sch.find_current_period()
            except Exception as e:
                log(f"find_current_period 异常: {e}")
                time.sleep(0.5)
                continue

            # 状态 key 变化 → 打条日志（prev_state_key 只在本轮处理完后再更新）
            key = (info["state"], info.get("next_period"), info.get("disabled"))
            state_changed = key != prev_state_key
            if state_changed:
                log(f"state 变化: {prev_state_key} → {key}")

            # === overlay 管理：状态驱动 + 探活 ===
            # 进入上课/预备铃时拉起，离开时关闭；运行期间每轮 poll 一次，
            # 被误关（进程退出）后 5 秒内自动重新拉起
            now_counting = info.get("is_counting", False)
            now_prebell = info.get("is_prebell", False)
            now_disabled = info.get("disabled", False)
            should_have = (now_counting or now_prebell) and not now_disabled

            if state_changed:
                log(f"[反应] should_have={should_have}  prev={prev_should_have} "
                    f"counting={now_counting} prebell={now_prebell}")
                if should_have:
                    ensure_overlay()
                else:
                    kill_overlay()
                prev_state_key = key
                prev_should_have = should_have
            elif should_have:
                ensure_overlay()      # 窗口被误关时自动拉起

            # 晚辅开始时展示当天作业（每天一次），交给独立进程，不阻塞这里
            ensure_homework(info)

            time.sleep(0.5)
    finally:
        kill_overlay()
        kill_ball()
        kill_homework()
        cloud_api.stop()
        auth.unlock_password_file()
        clean_pid()
        log("backend 退出")


if __name__ == "__main__":
    main()
