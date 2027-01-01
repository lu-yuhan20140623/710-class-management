"""
课程表后台常驻服务（进程独立运行，不靠 GUI 存活）
- 启动方式：pythonw.exe backend_service.py   （无控制台窗口）
- 职责：循环调度（刷新课节状态、判断该不该拉起 overlay）+ 信号处理
实现已迁至 C++ 核心（native/src/win_service.cpp）：PID 文件、overlay / 作业窗口 / 悬浮球
子进程的拉起与结束、后台更新检查线程都由 native.call("win.service.*") 完成，本文件只做转发。
- 与设置面板 (main.py) 通过共享的 json 文件通信，零 IPC
"""

import os
import sys
import time
import signal
from pathlib import Path
from datetime import datetime

if __package__ in (None, ""):  # 被当作脚本直接运行时，把代码根目录放进 sys.path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import auth
from core import native
from core import instance_guard
from core import paths
from store import schedule_core as sch
from net import lan_server
from net import cloud_api
from store import score_records

APP_DIR = paths.app_root()
LOG_FILE = APP_DIR / "backend.log"     # 简易日志（C++ 核心写同一个文件）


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
    """写 .backend.pid（C++ 侧负责内容与路径）。"""
    native.try_call("win.service.write_pid")


def clean_pid():
    """退出时删掉自己的 PID 文件（内容不是本进程则不动）。"""
    native.try_call("win.service.clean_pid")


def is_already_running() -> bool:
    """PID 文件存在且里面那个 PID 的进程还活着。"""
    ok, value = native.try_call("win.service.is_already_running")
    return bool(value) if ok else False


# ---------- Overlay / 作业窗口 / 悬浮球进程管理 ----------
# 拉起、探活、重启间隔（5 秒）、终止全在 C++ 核心，这里只是动作名字面转发
def ensure_overlay():
    """倒计时窗口探活：进程不在就重新拉起（最短间隔 5 秒，避免反复闪窗）。"""
    native.try_call("win.service.ensure_overlay")


def kill_overlay():
    """关掉 overlay 进程。"""
    native.try_call("win.service.kill_overlay")


def ensure_homework(info: dict):
    """晚辅开始时（当天）弹一次作业窗口；没有作业就不弹。

    只传核心实际使用的 day / disabled，避免 info 里的 time / datetime 对象
    导致 json.dumps 报「Object of type time is not JSON serializable」。
    """
    info = info or {}
    slim = {"day": info.get("day", -1), "disabled": bool(info.get("disabled", False))}
    native.try_call("win.service.ensure_homework", {"info": slim})


def kill_homework():
    native.try_call("win.service.kill_homework")


def ensure_ball():
    """悬浮球进程不在就拉起（最短间隔 5 秒，避免反复闪窗）。"""
    native.try_call("win.service.ensure_ball")


def kill_ball():
    """backend 退出时一并关掉悬浮球（没人保活就没有存在的意义）。"""
    native.try_call("win.service.kill_ball")


# ---------- 自动更新（开机自启时检查） ----------
def start_update_worker():
    """开机检查一次，之后每 6 小时检查；只检查不下载，下载由主界面显示进度。"""
    native.try_call("win.service.start_update_worker")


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
