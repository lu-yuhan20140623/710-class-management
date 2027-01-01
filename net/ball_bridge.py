"""悬浮球进程 ↔ 主界面进程协作的 Python 入口。

实现已迁至 C++ 核心（native/src/win_service.cpp），此处只做转发：
窗口查找、前台切换、PID 探活与请求文件读写都在 C++ 里。
"""

from core import native
from store.score_records import window_title
from core import paths

APP_DIR = paths.app_root()

REQUEST_FILE = APP_DIR / ".open_score.request"
SHOW_REQUEST_FILE = APP_DIR / ".show_ball.request"
BALL_PID_FILE = APP_DIR / ".ball.pid"
MAIN_TITLE = window_title()


def main_window_handle() -> int:
    """主界面窗口句柄；未运行时为 0。"""
    return int(native.call("win.ball.main_window_handle"))


def request_open_score(readonly: bool = False) -> bool:
    """请主界面打开学生积分；主界面未运行时返回 False。"""
    return bool(native.call("win.ball.request_open_score",
                            {"readonly": bool(readonly)}))


def take_open_score_request() -> str:
    """主界面调用：取走并清除请求，返回 "edit" / "readonly"；没有请求返回空串。"""
    return native.call("win.ball.take_open_score_request")


def pid_alive(pid: int) -> bool:
    """判断进程是否还活着（不发送信号，不会误杀）。"""
    return bool(native.call("win.ball.pid_alive", {"pid": int(pid)}))


def ball_pid() -> int:
    return int(native.call("win.ball.ball_pid"))


def ball_running() -> bool:
    """悬浮球进程是否在跑（隐藏状态也算在跑）。"""
    return bool(native.call("win.ball.ball_running"))


def request_show_ball() -> bool:
    """请已隐藏的悬浮球重新显示；悬浮球进程没在跑时返回 False。"""
    return bool(native.call("win.ball.request_show_ball"))


def take_show_ball_request() -> bool:
    """悬浮球调用：取走并清除显示请求。"""
    return bool(native.call("win.ball.take_show_ball_request"))


def activate_main_window() -> bool:
    """把主界面从任务栏还原并切到前台。"""
    return bool(native.call("win.ball.activate_main_window"))
